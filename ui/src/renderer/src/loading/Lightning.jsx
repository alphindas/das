// Short lightning flickers beside the head. A bolt is drawn, stays about a tenth of a
// second and is wiped; between flickers nothing runs at all.

import { useEffect, useRef } from 'react'

// Where bolts start and end, as fractions of the canvas: from beside the neck, outwards.
const PATHS = [
  [0.36, 0.5, 0.06, 0.22],
  [0.37, 0.56, 0.12, 0.8],
  [0.4, 0.42, 0.22, 0.06],
  [0.64, 0.5, 0.94, 0.24],
  [0.63, 0.56, 0.9, 0.78],
  [0.6, 0.42, 0.79, 0.07]
]

// A straight line, bent again and again at its middle: a jagged bolt.
function jagged(from, to, spread, depth) {
  if (depth === 0) return [from, to]
  const middle = [
    (from[0] + to[0]) / 2 + (Math.random() - 0.5) * spread,
    (from[1] + to[1]) / 2 + (Math.random() - 0.5) * spread
  ]
  const first = jagged(from, middle, spread / 2, depth - 1)
  return [...first, ...jagged(middle, to, spread / 2, depth - 1).slice(1)]
}

function stroke(context, points, width, color) {
  context.beginPath()
  points.forEach(([x, y], i) => (i ? context.lineTo(x, y) : context.moveTo(x, y)))
  context.lineWidth = width
  context.strokeStyle = color
  context.stroke()
}

function drawBolt(context, width, height) {
  const [x1, y1, x2, y2] = PATHS[Math.floor(Math.random() * PATHS.length)]
  const points = jagged([x1 * width, y1 * height], [x2 * width, y2 * height], width * 0.09, 5)
  const fork = points[Math.floor(points.length * (0.3 + Math.random() * 0.4))]
  const forkEnd = [
    fork[0] + (x2 - x1) * width * 0.35,
    fork[1] + (Math.random() - 0.5) * height * 0.3
  ]
  context.shadowColor = '#1e8bff'
  context.shadowBlur = 16
  stroke(context, points, 3.5, 'rgba(40, 140, 255, 0.75)')
  stroke(context, jagged(fork, forkEnd, width * 0.04, 4), 1.5, 'rgba(90, 180, 255, 0.7)')
  context.shadowBlur = 0
  stroke(context, points, 1.2, 'rgba(230, 248, 255, 0.95)')
}

export default function Lightning({ running }) {
  const canvasRef = useRef(null)

  useEffect(() => {
    if (!running) return undefined
    const canvas = canvasRef.current
    const context = canvas.getContext('2d')
    let timer = 0

    function wipe() {
      context.clearRect(0, 0, canvas.width, canvas.height)
      timer = setTimeout(flash, 1500 + Math.random() * 2500)
    }
    function flash() {
      canvas.width = canvas.clientWidth
      canvas.height = canvas.clientHeight
      drawBolt(context, canvas.width, canvas.height)
      if (Math.random() > 0.4) drawBolt(context, canvas.width, canvas.height)
      timer = setTimeout(wipe, 120)
    }

    timer = setTimeout(flash, 250)
    return () => {
      clearTimeout(timer)
      context.clearRect(0, 0, canvas.width, canvas.height)
    }
  }, [running])

  return <canvas className="lightning" ref={canvasRef} aria-hidden="true" />
}
