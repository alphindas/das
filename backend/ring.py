"""Ringing: play the sound for what is due, and listen for the wake word while it plays.

ring() only makes the noise and says how it ended; voice_loop.py decides what that means.
It ends when:
  "wake"     you said the wake word (the same check that interrupts DAS's speech)
  "stop" / "snooze"   a button on screen
  "timeout"  nobody answered: 5 minutes for an alarm, 2 for a timer
  "spoken"   only reminders: said once, nothing to wait for

For alarms and timers (not reminders) a muted or very quiet PC is raised to 30 percent, and
the exact earlier level and mute state are put back however the ring ends.
"""

import queue
import time

from backend import alert_text, config
from backend.audio import chime, system_volume
from backend.audio.tts import synthesize
from backend.audio.wake import is_wake_word

LOUD_KINDS = ("alarm", "timer")


def raise_volume():
    """Make sure an alarm can be heard. Returns what to restore, or None if nothing changed."""
    try:
        percent, muted = system_volume.get()
        if not muted and percent >= config.ALARM_MIN_VOLUME:
            return None
        system_volume.put(max(percent, config.ALARM_MIN_VOLUME), muted=False)
        return percent, muted
    except Exception as e:              # ring at whatever volume there is
        print(f"[DAS] Could not change the volume ({type(e).__name__}).")
        return None


def restore_volume(before):
    if before is None:
        return
    try:
        system_volume.put(before[0], muted=before[1])
    except Exception as e:
        print(f"[DAS] Could not restore the volume ({type(e).__name__}).")


def _speech(rows):
    """[(text, clips)] for the announcements. If speech fails, the sound still rings."""
    spoken = []
    for row in rows:
        line = alert_text.announcement(row, row["lang"])
        try:
            spoken.append((line, synthesize(line, row["lang"])))
        except Exception as e:
            print(f"[DAS] Could not speak the announcement ({type(e).__name__}).")
    return spoken


def ring(rows, player, mic, wake, actions, info=None):
    """rows: the due items, rung together. actions: queue of "stop" / "snooze" from the UI.
    Returns "wake", "stop", "snooze", "timeout" or "spoken". For "wake", info["woke_at"]
    gets the time (perf_counter) the wake word was heard: your answer starts there."""
    kinds = {row["kind"] for row in rows}
    limits = [seconds for kind, seconds in (("alarm", config.ALARM_RING_SECONDS),
                                            ("timer", config.TIMER_RING_SECONDS)) if kind in kinds]
    repeating = "alarm" if "alarm" in kinds else "timer"
    spoken = _speech(rows)
    before = raise_volume() if kinds & set(LOUD_KINDS) else None
    try:
        player.start()
        player.new_turn()
        if "reminder" in kinds:
            player.add("", chime.pattern("reminder"))
        for line, clips in spoken:
            player.add(line, clips)
        deadline = time.monotonic() + max(limits) if limits else None
        mic.flush()
        wake.reset()
        while True:
            frame = mic.read()
            if is_wake_word(wake, frame)[0]:
                print("[DAS] The wake word stopped the ringing.")
                if info is not None:
                    info["woke_at"] = time.perf_counter()
                return "wake"
            try:
                return actions.get_nowait()
            except queue.Empty:
                pass
            if deadline is not None and time.monotonic() >= deadline:
                return "timeout"
            if player.is_idle():
                if deadline is None:
                    return "spoken"
                player.add("", chime.pattern(repeating))
    finally:
        player.stop()              # silence within 20 ms
        player.close()
        restore_volume(before)
