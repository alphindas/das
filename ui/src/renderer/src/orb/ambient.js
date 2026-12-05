// The slow decorative motion (rings, dust, panel shimmer, the network graph, the loading
// screen's blinking parts), moved from the orb's own frame loop instead of CSS animations.
//
// Why: a running CSS animation makes Chromium redraw at the SCREEN's rate (144 Hz here).
// Measured while awake: about 73% of the integrated GPU with CSS animations. Moved here,
// the screen is redrawn only when the orb is, and each thing only as often as it needs.
//
// The orb calls this once per frame, and not at all while asleep or in reduced effects.

const SHIMMER_CYCLE = 8 // seconds; the light crosses the panel in the first 2.4
const DUST_PIXELS_PER_SECOND = 330 / 48
const STRIPE_PIXELS_PER_SECOND = 311 / 6

const all = (selector) => document.querySelectorAll(selector)

// The soft halo behind the orb swells once every 6 seconds while awake. Asleep it is held
// still at its middle strength, to keep sleeping cheap. The value moves in steps of 0.01
// and is only written when it changes.
export function breathe(now, asleep) {
  const swell = asleep ? 0 : Math.sin((now / 6000) * Math.PI * 2)
  const value = (0.86 + 0.14 * swell).toFixed(2)
  for (const halo of all('.orb-glow')) {
    if (halo.style.opacity !== value) halo.style.opacity = value
  }
}

export function createAmbient() {
  let time = 0 // only counts while things move, so nothing jumps after a pause
  let ticks = 0
  const angles = new WeakMap()

  return function move(dt, busy) {
    time += dt
    ticks += 1

    // Rings: data-turn is seconds per turn (negative = backwards), data-busy while thinking.
    for (const ring of all('.ring-turn')) {
      const period = Number((busy && ring.dataset.busy) || ring.dataset.turn)
      const angle = ((angles.get(ring) ?? 0) + (360 * dt) / period) % 360
      angles.set(ring, angle)
      ring.style.rotate = `${angle.toFixed(2)}deg`
    }

    for (const circle of all('.step.running circle')) circle.style.rotate = `${(time * 400) % 360}deg`

    if (ticks % 2 === 0) {
      all('.shimmer').forEach((light, i) => {
        const part = ((time + i * 1.4) % SHIMMER_CYCLE) / (SHIMMER_CYCLE * 0.3)
        light.style.transform = `translateX(${(-110 + Math.min(1, part) * 370).toFixed(1)}%)`
      })
      for (const stripes of all('.progress > span')) {
        stripes.style.backgroundPositionX = `${-((time * STRIPE_PIXELS_PER_SECOND) % 311).toFixed(1)}px`
      }
      for (const eye of all('.eye')) {
        eye.style.opacity = (0.675 - 0.325 * Math.cos((time / 2.4) * Math.PI * 2)).toFixed(3)
      }
      all('.dots i').forEach((dot, i) => {
        const part = (time - i * 0.15 + 1.5) % 1.5
        dot.style.opacity = (0.25 + 0.75 * Math.max(0, 1 - Math.abs(part - 0.375) / 0.45)).toFixed(3)
      })
    }

    // The network graph slides from one sample to the next (see panels/Sparkline.jsx).
    if (ticks % 4 === 0) {
      for (const graph of all('.sparkline canvas[data-start]')) {
        const done = (performance.now() - Number(graph.dataset.start)) / Number(graph.dataset.lasts)
        graph.style.transform = `translateX(${(Math.min(1, done) * Number(graph.dataset.shift)).toFixed(3)}%)`
      }
    }

    // The dust covers the whole window, so it is the dearest to redraw: about 10 times a second.
    if (ticks % 6 === 0) {
      const y = -((time * DUST_PIXELS_PER_SECOND) % 330)
      for (const dust of all('.dust')) dust.style.transform = `translateY(${y.toFixed(1)}px)`
    }
  }
}
