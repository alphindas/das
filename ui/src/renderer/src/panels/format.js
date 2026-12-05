// How the panel numbers are written. Pure functions (tested in ui/tests/format.test.mjs).
// Anything that is not a real number becomes a dash: no made-up values.

export const DASH = '—'

export function isNumber(value) {
  return typeof value === 'number' && Number.isFinite(value)
}

export function percent(value) {
  return isNumber(value) ? `${Math.round(value)}%` : DASH
}

// 0.914 -> "91%"
export function share(value) {
  return isNumber(value) ? `${Math.round(value * 100)}%` : DASH
}

export function rate(bytesPerSecond) {
  if (!isNumber(bytesPerSecond)) return DASH
  if (bytesPerSecond >= 1024 * 1024) return `${(bytesPerSecond / (1024 * 1024)).toFixed(1)} MB/s`
  if (bytesPerSecond >= 10 * 1024) return `${Math.round(bytesPerSecond / 1024)} KB/s`
  return `${(bytesPerSecond / 1024).toFixed(1)} KB/s`
}

// 88123 -> "88K"
export function tokens(value) {
  if (!isNumber(value)) return DASH
  if (value >= 1000) return `${Math.round(value / 1000)}K`
  return String(Math.round(value))
}

export function duration(seconds) {
  if (!isNumber(seconds)) return DASH
  const total = Math.max(0, Math.round(seconds))
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  if (hours) return `${hours}h ${minutes}m`
  if (minutes) return `${minutes}m ${total % 60}s`
  return `${total}s`
}

export function ago(seconds) {
  if (!isNumber(seconds)) return ''
  if (seconds < 60) return 'just now'
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`
  return `${Math.floor(seconds / 3600)} h ago`
}

// "used up · back in ~3 h". until and now are in seconds since 1970.
export function backIn(until, now) {
  if (!isNumber(until) || until <= now) return ''
  const minutes = Math.ceil((until - now) / 60)
  return minutes >= 90 ? `back in ~${Math.round(minutes / 60)} h` : `back in ~${minutes} min`
}

export function milliseconds(value) {
  if (!isNumber(value)) return DASH
  return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${Math.round(value)} ms`
}

export function modelName(model) {
  return typeof model === 'string' && model ? model.split('/').pop().slice(0, 28) : DASH
}

export function clock(date) {
  return date.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
}

export function day(date) {
  return date.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short' })
}

// An alert's time as { time: "6:00 AM", when: "today" | "tomorrow" | "Mon, 7 Dec" }.
export function alertTime(dueAt, now = new Date()) {
  const due = new Date(dueAt)
  if (typeof dueAt !== 'string' || Number.isNaN(due.getTime())) return null
  const time = due.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' })
  const midnight = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
  const days = Math.round((midnight(due) - midnight(now)) / 86400000)
  return { time, when: days === 0 ? 'today' : days === 1 ? 'tomorrow' : day(due) }
}
