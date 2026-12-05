// Time, weather, the next alarm or reminder, and the Claude Code job.
// Times and states only: no reminder texts and no project names (the screen may be shown).

import { useEffect, useState } from 'react'
import Panel, { Icon, ICONS } from './Panel'
import AnimatedNumber from './AnimatedNumber'
import { DASH, ago, alertTime, clock, day, duration, isNumber } from './format'

// The current time, once a second, only while the window can be seen.
export function useNow(active) {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    if (!active) return undefined
    setNow(new Date())
    const timer = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(timer)
  }, [active])
  return now
}

function TimePanel({ now }) {
  return (
    <Panel title="TIME" className="time-panel">
      <div className="time key-number">{clock(now)}</div>
      <div className="date">{day(now)}</div>
    </Panel>
  )
}

function WeatherPanel({ weather, animate }) {
  return (
    <Panel title="WEATHER" className="weather-panel">
      <div className="weather">
        <Icon path={ICONS.cloud} size={46} />
        <div>
          <div>{weather?.place ?? DASH}</div>
          <div className="temperature key-number">
            <AnimatedNumber value={weather?.temp} format={(t) => `${Math.round(t)}°C`} animate={animate} />
          </div>
          <div>{weather?.condition ?? DASH}</div>
        </div>
      </div>
      {weather && (
        <small className="muted">
          {weather.stale && isNumber(weather.read_at)
            ? `as of ${clock(new Date(weather.read_at * 1000))}`
            : `high ${weather.high}° · rain ${weather.rain}%`}
        </small>
      )}
    </Panel>
  )
}

const KINDS = { alarm: 'Alarm', timer: 'Timer', reminder: 'Reminder' }

function NextPanel({ next, now }) {
  const found = next?.kind ? alertTime(next.due_at, now) : null
  let text = DASH
  if (next && !next.kind) text = 'Nothing set'
  else if (found) text = `${KINDS[next.kind] ?? 'Alert'} ${found.time}`

  return (
    <Panel className="small-panel">
      <Icon path={ICONS.bell} size={28} />
      <div>
        <h2 className="panel-title">
          NEXT <span>{'//'}</span>
        </h2>
        <div>
          {text}
          {found && found.when !== 'today' && <small className="muted"> {found.when}</small>}
        </div>
      </div>
    </Panel>
  )
}

const OUTCOMES = { ok: 'done', failed: 'failed', timeout: 'timed out', cancelled: 'stopped' }

function ClaudeCodePanel({ coding, receivedAt, now }) {
  // The backend sends the seconds now and then; the screen counts on from there.
  const since = Math.max(0, (now.getTime() - receivedAt) / 1000)
  let text = DASH
  let dot = ''
  if (coding?.state === 'idle') text = 'idle'
  if (coding?.state === 'running') {
    text = `running ${duration(coding.seconds + since)}`
    dot = 'good'
  }
  if (coding?.state === 'last') {
    text = `last: ${OUTCOMES[coding.outcome] ?? 'ended'} · ${ago(coding.ago + since)}`
  }

  return (
    <Panel className="small-panel">
      <Icon path={ICONS.terminal} size={28} />
      <div>
        <h2 className="panel-title">
          CLAUDE CODE <span>{'//'}</span>
        </h2>
        <div>
          {dot && <i className={`dot ${dot}`} />}
          {text}
        </div>
      </div>
    </Panel>
  )
}

export default function RightColumn({ dashboard, codingAt, visible, animate }) {
  const now = useNow(visible)
  return (
    <aside className="column right">
      <TimePanel now={now} />
      <WeatherPanel weather={dashboard.weather} animate={animate} />
      <NextPanel next={dashboard.next} now={now} />
      <ClaudeCodePanel coding={dashboard.coding} receivedAt={codingAt} now={now} />
    </aside>
  )
}
