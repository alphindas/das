// The two window sizes, and putting a remembered position back safely.
// Pure functions: tested in ui/tests/window-state.test.mjs.

export const MODES = {
  compact: { width: 480, height: 720, minWidth: 380, minHeight: 560 },
  dashboard: { width: 1280, height: 720, minWidth: 960, minHeight: 600 }
}

export function cleanMode(mode) {
  return Object.hasOwn(MODES, mode) ? mode : 'dashboard'
}

function isRect(r) {
  return Boolean(r) && ['x', 'y', 'width', 'height'].every((key) => Number.isFinite(r[key]))
}

// Only well-formed rectangles are kept from the settings file.
export function cleanBounds(saved) {
  const bounds = {}
  for (const mode of Object.keys(MODES)) {
    const r = saved?.[mode]
    if (isRect(r)) bounds[mode] = { x: r.x, y: r.y, width: r.width, height: r.height }
  }
  return bounds
}

function overlap(a, b) {
  const width = Math.min(a.x + a.width, b.x + b.width) - Math.max(a.x, b.x)
  const height = Math.min(a.y + a.height, b.y + b.height) - Math.max(a.y, b.y)
  return Math.max(0, width) * Math.max(0, height)
}

// Where to put the window for a mode.
//   saved      - the remembered rectangle for this mode, or undefined
//   workAreas  - the usable rectangle of each screen, the main screen first
// A remembered position that is no longer on any screen is dropped (the size is kept),
// and the window is never bigger than the screen it is on.
export function boundsFor(mode, saved, workAreas) {
  const spec = MODES[cleanMode(mode)]
  let area = workAreas[0]
  const remembered = isRect(saved) ? saved : null
  let onScreen = false
  if (remembered) {
    const best = [...workAreas].sort((a, b) => overlap(remembered, b) - overlap(remembered, a))[0]
    // At least a 100 x 100 piece must be visible, or you could not get hold of it.
    onScreen = overlap(remembered, best) >= 100 * 100
    if (onScreen) area = best
  }
  const width = Math.round(Math.min(area.width, Math.max(spec.minWidth, remembered?.width ?? spec.width)))
  const height = Math.round(Math.min(area.height, Math.max(spec.minHeight, remembered?.height ?? spec.height)))
  const clamp = (value, low, high) => Math.round(Math.min(Math.max(value, low), Math.max(low, high)))
  const x = onScreen ? remembered.x : area.x + (area.width - width) / 2
  const y = onScreen ? remembered.y : area.y + (area.height - height) / 2
  return {
    x: clamp(x, area.x, area.x + area.width - width),
    y: clamp(y, area.y, area.y + area.height - height),
    width,
    height
  }
}

// The minimum size for a mode, never bigger than the screen.
export function minimumFor(mode, area) {
  const spec = MODES[cleanMode(mode)]
  return [Math.min(spec.minWidth, area.width), Math.min(spec.minHeight, area.height)]
}
