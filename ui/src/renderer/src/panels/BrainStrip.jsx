// The model that answered, today's tokens, the prompt cache, Sarvam credits and how
// long the last turn took.

import Panel, { Bar, Icon, ICONS } from './Panel'
import AnimatedNumber from './AnimatedNumber'
import { useNow } from './RightPanels'
import { DASH, backIn, isNumber, milliseconds, modelName, share, tokens } from './format'

const PARTS = [
  ['listen', 'Listen'],
  ['think', 'Think'],
  ['speak', 'Speak']
]

function Latency({ latency }) {
  const known = PARTS.filter(([key]) => isNumber(latency?.[key]) && latency[key] > 0)
  const sum = known.reduce((total, [key]) => total + latency[key], 0)

  return (
    <div className="brain-cell latency">
      <span>Latency ({isNumber(latency?.total) ? `${milliseconds(latency.total)} to first sound` : DASH})</span>
      <div className="split">
        {known.map(([key]) => (
          <span key={key} className={`split-${key}`} style={{ flexGrow: latency[key] / sum }} />
        ))}
      </div>
      <div className="legend">
        {PARTS.map(([key, name]) => (
          <span key={key}>
            <i className={`dot split-${key}`} />
            {name} {milliseconds(latency?.[key])}
          </span>
        ))}
      </div>
    </div>
  )
}

export default function BrainStrip({ brain, visible, animate }) {
  const now = useNow(visible) // for "back in ~3 h"
  const row = brain?.tokens
  const usedUp = row ? backIn(row.used_up_until, now.getTime() / 1000) : ''
  const limit = isNumber(row?.limit) ? row.limit : null

  return (
    <Panel title="BRAIN" className="brain-strip">
      <div className="brain-row">
        <div className="brain-cell model">
          <Icon path={ICONS.brain} size={40} />
          <div>
            <span>Model{brain?.route ? ` · ${brain.route} route` : ''}</span>
            <strong>{modelName(brain?.model)}</strong>
          </div>
        </div>

        <div className="brain-cell">
          <span>Tokens, 24 h</span>
          <strong className="key-number">
            {usedUp ? (
              'used up'
            ) : (
              <>
                {row ? '~' : ''}
                <AnimatedNumber value={row?.used} format={tokens} animate={animate} />
                {` / ${limit ? tokens(limit) : DASH}`}
              </>
            )}
          </strong>
          {usedUp ? <small className="muted">{usedUp}</small> : <Bar value={limit ? (row.used / limit) * 100 : 0} />}
        </div>

        <div className="brain-cell">
          <span>Cache hit</span>
          <strong className="key-number">
            <AnimatedNumber value={brain?.cache_hit} format={share} animate={animate} />
          </strong>
          <Bar value={(brain?.cache_hit ?? 0) * 100} />
          <small className="muted">24 h: {share(brain?.cache_day)}</small>
        </div>

        <div className="brain-cell">
          <span>Sarvam credits</span>
          <strong className="key-number">
            {isNumber(brain?.sarvam) ? '≈ ₹' : ''}
            <AnimatedNumber value={brain?.sarvam} format={(n) => String(Math.round(n))} animate={animate} />
          </strong>
          <small className="muted">estimate</small>
        </div>

        <Latency latency={brain?.latency} />
      </div>
    </Panel>
  )
}
