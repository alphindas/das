// Network traffic over the last samples. The canvas is redrawn only when a sample
// arrives; in between it is slid along by orb/ambient.js.

import { useEffect, useRef } from 'react'

export const SAMPLES = 60
const WIDTH = 300
const HEIGHT = 46

export default function Sparkline({ values, smooth }) {
  const canvasRef = useRef(null)
  const lastRef = useRef(performance.now())

  useEffect(() => {
    const canvas = canvasRef.current
    const context = canvas.getContext('2d')
    const step = WIDTH / (SAMPLES - 1)
    context.clearRect(0, 0, canvas.width, canvas.height)

    if (values.length > 1) {
      const top = Math.max(2048, ...values) // quiet traffic stays low, not stretched to the top
      const offset = (SAMPLES + 1 - values.length) * step
      context.beginPath()
      values.forEach((value, i) => {
        const x = offset + i * step
        const y = HEIGHT - 2 - (value / top) * (HEIGHT - 6)
        if (i === 0) context.moveTo(x, y)
        else context.lineTo(x, y)
      })
      context.strokeStyle = '#27c4f5'
      context.lineWidth = 1.5
      context.stroke()
      context.lineTo(offset + (values.length - 1) * step, HEIGHT)
      context.lineTo(offset, HEIGHT)
      context.fillStyle = 'rgba(39, 196, 245, 0.14)'
      context.fill()
    }

    // The newest point starts one step outside on the right and slides in.
    const now = performance.now()
    const seconds = Math.min(6, (now - lastRef.current) / 1000)
    lastRef.current = now
    const shift = (-step / (WIDTH + step)) * 100
    if (smooth) {
      Object.assign(canvas.dataset, { start: now, lasts: seconds * 1000, shift })
      canvas.style.transform = 'translateX(0)'
    } else {
      delete canvas.dataset.start
      canvas.style.transform = `translateX(${shift}%)`
    }
  }, [values, smooth])

  const extra = (WIDTH / (SAMPLES - 1) / WIDTH) * 100

  return (
    <div className="sparkline">
      <canvas
        ref={canvasRef}
        width={WIDTH + WIDTH / (SAMPLES - 1)}
        height={HEIGHT}
        style={{ width: `${100 + extra}%` }}
      />
    </div>
  )
}
