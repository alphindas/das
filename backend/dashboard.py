"""The numbers on the dashboard panels. Real data only: what cannot be read is sent as null
and the screen shows a dash.

Privacy (the dashboard may be on screen in a demo): counts and times only. No mail subjects,
calendar titles, reminder texts, Wi-Fi network names, project names or tool arguments.

Message: {"type": "dashboard", "<section>": {...}, ...}. Only sections that changed are sent;
a UI that connects gets all of them (snapshot).

Two threads. The quick loop (system, next alert, coding job, brain, chips) ticks once a
second. The slow loop (Windows radios, weather) may block for many seconds. Neither does
anything while no UI is connected.
"""

import json
import threading
import time

import psutil

from backend import config
from backend.audio import failover
from backend.brain import groq_usage, router
from backend.coding import job as coding
from backend.jobs import tracker
from backend.memory import store
from backend.tools import reminders, weather, windows_settings

TICK = 1.0
SYSTEM_AWAKE, SYSTEM_ASLEEP = 2, 5       # seconds between system samples
NEXT_EVERY = 5
CHIPS_EVERY = 2
COUNTS_EVERY = 10                        # memories, jobs, token count
CODING_EVERY = 10                        # while a job runs (the screen counts up by itself)
RADIO_EVERY = 60
WEATHER_EVERY = 15 * 60
WEATHER_RETRY = 5 * 60
WEATHER_STALE = 3 * 3600
SKIP_ADAPTERS = ("loopback", "vethernet", "isatap", "teredo")


def _safe(label, read, default=None):
    """One panel failing must not take the others with it."""
    try:
        return read()
    except Exception as e:
        print(f"[DAS] Dashboard: could not read {label} ({type(e).__name__}).")
        return default


def latency_split(values):
    """One turn's stages as listen / think / speak, in milliseconds (None = did not happen)."""
    def add(*stages):
        found = [values[s] for s in stages if values.get(s) is not None]
        return sum(found) if found else None
    return {"listen": add("vad", "stt"), "think": add("llm_first_token", "tools"),
            "speak": add("tts_first_audio"), "total": values.get("total")}


def groq_row(model, limits, totals=None):
    """Tokens used in the last 24 h on one model, its limit, and whether Groq says it is used up."""
    totals = groq_usage.totals() if totals is None else totals
    # Our own Groq calls mark `limits`; the evals (another program) mark the file.
    marks = [limits.until(model), router.Limits(config.GROQ_LIMITS_FILE).until(model)]
    until = max((m for m in marks if m), default=None)
    return {"model": model, "used": totals.get(model, {}).get("used", 0),
            "limit": groq_usage.daily_limit(model), "used_up_until": until}


class Dashboard:
    def __init__(self, assistant, client_count):
        """assistant: the voice loop (send, state, limits, agent, conversation).
        client_count(): how many UIs are connected."""
        self.assistant = assistant
        self.client_count = client_count
        self._lock = threading.RLock()
        self._sent = {}                  # section -> the JSON last sent
        self._due = {}                   # section -> when to read it again
        self._stop = threading.Event()
        self._latency = None
        self._net = None                 # (time, bytes sent, bytes received)
        self._system = None
        self._radios = {"wifi": None, "bluetooth": None}
        self._weather = None             # the last good answer
        self._weather_due = 0.0
        self._radio_due = 0.0
        self._counts = None              # (memories, jobs, token totals), read now and then
        self._counts_at = 0.0
        self._cpu_times = psutil.cpu_times()
        self._cpu_at = time.monotonic()

    # ---------- threads ----------
    def start(self):
        for name, loop in (("dashboard", self._quick_loop), ("dashboard-slow", self._slow_loop)):
            threading.Thread(target=loop, name=name, daemon=True).start()

    def stop(self):
        self._stop.set()

    def _quick_loop(self):
        while not self._stop.wait(TICK):
            if self.client_count():
                _safe("the panels", self.tick)

    def _slow_loop(self):
        while not self._stop.wait(TICK):
            if self.client_count():
                _safe("the radios and weather", self.slow_tick)

    def tick(self, now=None):
        now = time.monotonic() if now is None else now
        asleep = self.assistant.state == "sleeping"
        for section, every, read in (
                ("system", SYSTEM_ASLEEP if asleep else SYSTEM_AWAKE, self.system),
                ("next", NEXT_EVERY, self.next_alert),
                ("coding", 1, self.coding),
                ("brain", COUNTS_EVERY, self.brain),
                ("chips", CHIPS_EVERY, self.chips)):
            if now >= self._due.get(section, 0):
                self._due[section] = now + every
                self._publish({section: _safe(section, read)})

    def slow_tick(self, now=None):
        now = time.monotonic() if now is None else now
        if now >= self._radio_due:
            self._radio_due = now + RADIO_EVERY
            self.read_radios()
        if now >= self._weather_due:
            ok = self.read_weather()
            self._weather_due = now + (WEATHER_EVERY if ok else WEATHER_RETRY)
            self._publish({"weather": self.weather()})

    # ---------- sending ----------
    def _publish(self, sections):
        with self._lock:
            changed = {}
            for name, value in sections.items():
                # A running job's seconds change all the time: send those only now and then.
                key = value
                if name == "coding" and value and value.get("state") != "idle":
                    key = {**value, "seconds": int(value.get("seconds", 0) // CODING_EVERY),
                           "ago": int(value.get("ago", 0) // 60)}
                text = json.dumps(key, sort_keys=True)
                if self._sent.get(name) != text:
                    self._sent[name] = text
                    changed[name] = value
        if changed:
            self.assistant.send({"type": "dashboard", **changed})

    def snapshot(self):
        """Everything, for a UI that has just connected. Does not wait for radios or weather."""
        with self._lock:
            return {"type": "dashboard",
                    "system": _safe("system", self.system), "next": _safe("next", self.next_alert),
                    "coding": _safe("coding", self.coding), "brain": _safe("brain", self.brain),
                    "chips": _safe("chips", self.chips), "weather": self.weather()}

    def turn_done(self, latency_values):
        """After each turn: the brain panel and the counts change."""
        with self._lock:
            self._latency = latency_split(latency_values)
            self._counts = None
        self.refresh()

    def refresh(self):
        if self.client_count():
            self._publish({"brain": _safe("brain", self.brain), "chips": _safe("chips", self.chips)})

    # ---------- the sections ----------
    def system(self):
        with self._lock:
            now = time.monotonic()
            if self._system and now - self._system[0] < 1.0:     # too soon for a fair CPU figure
                return {**self._system[1], **self._radio_part()}
            battery = psutil.sensors_battery()
            data = {
                "cpu": self._cpu(now),
                "ram": round(psutil.virtual_memory().percent),
                "battery": None if battery is None else
                           {"percent": round(battery.percent), "plugged": bool(battery.power_plugged)},
                "net": self._network(now),
                "wifi_connected": self._wifi_connected(),
            }
            self._system = (now, data)
            return {**data, **self._radio_part()}

    def _cpu(self, now):
        """Percent of CPU time that was busy since the last sample, or None (too soon to say).
        (psutil.cpu_percent keeps its last sample per THREAD, so it said 0 from a new one.)"""
        if now - self._cpu_at < 0.5:
            return None
        before, self._cpu_times, self._cpu_at = self._cpu_times, psutil.cpu_times(), now
        busy = (self._cpu_times.user - before.user) + (self._cpu_times.system - before.system)
        total = busy + (self._cpu_times.idle - before.idle)
        return round(100 * min(1.0, max(0.0, busy / total))) if total > 0 else None

    def _radio_part(self):
        return {"wifi_on": self._radios["wifi"], "bluetooth_on": self._radios["bluetooth"]}

    def _network(self, now):
        """Bytes per second up and down since the last sample."""
        sent = received = 0
        for name, counters in psutil.net_io_counters(pernic=True).items():
            if not any(skip in name.lower() for skip in SKIP_ADAPTERS):
                sent += counters.bytes_sent
                received += counters.bytes_recv
        before, self._net = self._net, (now, sent, received)
        if before is None or now <= before[0]:
            return None
        seconds = now - before[0]
        return {"up": round(max(0, sent - before[1]) / seconds),
                "down": round(max(0, received - before[2]) / seconds)}

    @staticmethod
    def _wifi_connected():
        """Is a Wi-Fi adapter up? (Never the network's name.)"""
        cards = [card for name, card in psutil.net_if_stats().items() if name.lower().startswith("wi-fi")]
        return any(card.isup for card in cards) if cards else None

    def read_radios(self):
        for name in self._radios:
            try:
                self._radios[name] = bool(windows_settings.radio_is_on(name))
            except Exception:                    # no such radio, or Windows did not answer
                self._radios[name] = None

    def read_weather(self):
        """True if the service answered."""
        try:
            found = weather.today_numbers()
        except Exception as e:
            print(f"[DAS] Dashboard: no weather ({type(e).__name__}).")
            return False
        self._weather = {"place": found["place"], "temp": found["now"],
                         "condition": weather.condition(found["code"]), "high": found["high"],
                         "rain": found["rain"], "read_at": time.time()}
        return True

    def weather(self):
        """The last answer, if it is not too old; "stale" when it is older than usual."""
        saved = self._weather
        if saved is None:
            return None
        age = time.time() - saved["read_at"]
        if age > WEATHER_STALE:
            return None
        return {**saved, "stale": age > WEATHER_EVERY + WEATHER_RETRY}

    def next_alert(self):
        row = reminders.next_pending_alert()
        return {"kind": row["kind"], "due_at": row["due_at"]} if row else {"kind": None, "due_at": None}

    def coding(self):
        running = coding.manager.running()
        if running:
            return {"state": "running", "seconds": round(running["seconds"])}
        last = coding.manager.last
        if last:
            return {"state": "last", "outcome": last.get("outcome"),
                    "seconds": round(last.get("seconds", 0)),
                    "ago": round(time.time() - last["ended"]) if last.get("ended") else 0}
        return {"state": "idle"}

    def _slow_counts(self):
        with self._lock:
            now = time.monotonic()
            if self._counts is None or now - self._counts_at >= COUNTS_EVERY:
                self._counts = (_safe("memories", store.count), _safe("jobs", tracker.counts),
                                groq_usage.totals())
                self._counts_at = now
            return self._counts

    def brain(self):
        totals = self._slow_counts()[2]
        agent = getattr(self.assistant, "agent", None)
        turn = getattr(agent, "last_turn", None) or {}
        model = turn.get("model") or config.MODEL_SMALL
        prompt = turn.get("prompt_tokens") or 0
        day_prompt = sum(row.get("prompt", 0) for row in totals.values())
        day_cached = sum(row.get("cached", 0) for row in totals.values())
        sarvam = failover.health().usage.remaining()
        return {
            "model": model,
            "route": turn.get("route"),
            "cache_hit": round(turn.get("cached_tokens", 0) / prompt, 3) if prompt else None,
            "cache_day": round(day_cached / day_prompt, 3) if day_prompt else None,
            "tokens": groq_row(model, self.assistant.limits, totals),
            "sarvam": None if sarvam is None else round(sarvam, 1),
            "latency": self._latency,
        }

    def chips(self):
        memories, jobs, _ = self._slow_counts()
        return {"offline": bool(failover.health().offline()),
                "conversation_on": bool(self.assistant.conversation_on),
                "conversation_active": self.assistant.conversation is not None,
                "memories": memories, "jobs": jobs}
