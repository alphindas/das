// The four chips in the title bar: voice engine, conversation mode, memories, jobs.
// Counts only.

import { Icon, ICONS } from './Panel'
import { DASH, isNumber } from './format'

function Chip({ icon, children, dot }) {
  return (
    <span className="chip">
      <Icon path={ICONS[icon]} size={16} />
      <span className="chip-text">{children}</span>
      {dot && <i className={`dot ${dot}`} />}
    </span>
  )
}

export default function TopChips({ chips }) {
  const voice = !chips ? `VOICE ${DASH}` : chips.offline ? 'OFFLINE VOICE' : 'ONLINE VOICE'
  const conversation = !chips
    ? `CONVERSATION ${DASH}`
    : !chips.conversation_on
      ? 'CONVERSATION OFF'
      : chips.conversation_active
        ? 'IN CONVERSATION'
        : 'CONVERSATION MODE'
  const jobs = chips?.jobs

  return (
    <div className="chips">
      <Chip icon="mic" dot={chips && (chips.offline ? 'idle' : 'good')}>
        {voice}
      </Chip>
      <Chip icon="chat" dot={chips && (chips.conversation_on ? 'on' : 'idle')}>
        {conversation}
      </Chip>
      <Chip icon="brain">
        MEMORIES <b>{isNumber(chips?.memories) ? chips.memories : DASH}</b>
      </Chip>
      <Chip icon="jobs">
        JOBS <b>{jobs ? jobs.found : DASH}</b> found · <b>{jobs ? jobs.applied : DASH}</b> applied
      </Chip>
    </div>
  )
}
