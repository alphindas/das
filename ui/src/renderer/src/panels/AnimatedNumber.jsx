// A number that glides to its new value in about 300 ms. It writes into the page
// directly, so React does not re-render for every step. With "reduced effects" (or
// while DAS sleeps) the new value is shown at once.

import { useEffect, useRef } from 'react'
import { DASH, isNumber } from './format'

const MILLISECONDS = 300

export default function AnimatedNumber({ value, format, animate }) {
  const ref = useRef(null)
  const shownRef = useRef(null)
  const formatRef = useRef(format)
  formatRef.current = format

  useEffect(() => {
    const element = ref.current
    const write = (number) => {
      shownRef.current = number
      element.textContent = number === null ? DASH : formatRef.current(number)
    }
    const from = shownRef.current
    if (!isNumber(value)) {
      write(null)
      return undefined
    }
    if (!animate || from === null || from === value) {
      write(value)
      return undefined
    }
    const start = performance.now()
    let request = requestAnimationFrame(function step(now) {
      const t = Math.min(1, (now - start) / MILLISECONDS)
      write(from + (value - from) * (1 - (1 - t) ** 3))
      if (t < 1) request = requestAnimationFrame(step)
    })
    return () => cancelAnimationFrame(request)
  }, [value, animate])

  return <span ref={ref} />
}
