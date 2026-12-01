// The icon the particle stream flies to while DAS is using a tool.

import { TOOL_ANCHOR } from './states'

// Simple line drawings on a 24x24 grid.
const ICONS = {
  mail: { label: 'Mail', path: 'M3 6h18v12H3z M3 7l9 7 9-7' },
  browser: {
    label: 'Browser',
    path: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M3 12h18 M12 3c-5 5-5 13 0 18 M12 3c5 5 5 13 0 18'
  },
  calendar: { label: 'Calendar', path: 'M4 5h16v16H4z M4 10h16 M8 3v4 M16 3v4' },
  pc: { label: 'PC', path: 'M3 4h18v12H3z M9 20h6 M12 16v4' },
  code: { label: 'Code', path: 'M9 7l-5 5 5 5 M15 7l5 5-5 5' },
  jobs: { label: 'Jobs', path: 'M3 8h18v12H3z M9 8V4h6v4 M3 13h18' }
}

const UNKNOWN = { label: 'Tool', path: 'M12 4v16 M4 12h16' }

// Turn the -1..1 anchor into CSS percentages.
const position = {
  left: `${((TOOL_ANCHOR.x + 1) / 2) * 100}%`,
  top: `${((1 - TOOL_ANCHOR.y) / 2) * 100}%`
}

export default function ToolIcon({ tool, visible }) {
  const icon = Object.hasOwn(ICONS, tool ?? '') ? ICONS[tool] : UNKNOWN

  return (
    <div className={visible ? 'tool-icon visible' : 'tool-icon'} style={position} aria-hidden={!visible}>
      <svg viewBox="0 0 24 24" width="22" height="22">
        <path d={icon.path} />
      </svg>
      <span>{icon.label}</span>
    </div>
  )
}
