// A framed box with angled corners and a title, and the small line icons.

export function Icon({ path, size = 22 }) {
  return (
    <svg className="panel-icon" viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      <path d={path} />
    </svg>
  )
}

export const ICONS = {
  cpu: 'M7 7h10v10H7z M10 10h4v4h-4z M9 7V3 M15 7V3 M9 21v-4 M15 21v-4 M7 9H3 M7 15H3 M21 9h-4 M21 15h-4',
  ram: 'M3 8h18v8H3z M7 8v8 M11 8v8 M15 8v8 M5 16v3 M19 16v3',
  battery: 'M7 5h10v16H7z M10 5V3h4v2 M13 9l-3 4h4l-3 4',
  wifi: 'M2 9a15 15 0 0 1 20 0 M5 13a10 10 0 0 1 14 0 M8.5 16.5a5 5 0 0 1 7 0 M12 20h.01',
  bluetooth: 'M7 7l10 10-5 4V3l5 4L7 17',
  clock: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z M12 7v5l3 3',
  cloud: 'M7 18h10a4 4 0 0 0 0-8 6 6 0 0 0-11.5-1A4.5 4.5 0 0 0 7 18z',
  bell: 'M6 16V11a6 6 0 0 1 12 0v5l2 2H4z M10 21h4',
  terminal: 'M4 6l6 6-6 6 M12 18h8',
  brain:
    'M12 5a3 3 0 0 0-6 1 3.5 3.5 0 0 0-2 6 3.5 3.5 0 0 0 3 5.5 2.5 2.5 0 0 0 5 0z M12 5a3 3 0 0 1 6 1 3.5 3.5 0 0 1 2 6 3.5 3.5 0 0 1-3 5.5 2.5 2.5 0 0 1-5 0z',
  mic: 'M12 3a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z M5 11a7 7 0 0 0 14 0 M12 18v3',
  chat: 'M3 5h13v9H8l-5 4z M9 17h7l5 3V9h-2',
  jobs: 'M3 8h18v12H3z M9 8V4h6v4 M3 13h18'
}

export default function Panel({ title, className = '', children }) {
  return (
    <section className={`panel ${className}`}>
      <i className="shimmer" aria-hidden="true" />
      {title && (
        <h2 className="panel-title">
          {title} <span>{'//'}</span>
        </h2>
      )}
      {children}
    </section>
  )
}

export function Bar({ value }) {
  const width = Math.max(0, Math.min(100, Number(value) || 0))
  return (
    <span className="bar">
      <span style={{ transform: `scaleX(${width / 100})` }} />
    </span>
  )
}
