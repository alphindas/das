// The particle orb. React only creates and removes it. The animation runs in its
// own loop with plain Three.js, so React does not re-render 60 times a second.
//
// What changes React gives us:  `state` (which state to show)
// What we read every frame:     `liveRef` (mic level, speech level, token rate)
// What we write back:           `liveRef.current.fps`

import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { vertexShader, fragmentShader } from './shaders'
import { STATES, TOOL_ANCHOR, stateIndex } from './states'

const PARTICLE_COUNT = 20000
const FIELD_OF_VIEW = 45
const ORB_ROOM = 1.7 // how much space around the orb (radius 1) must stay visible
const TAU = Math.PI * 2

// Spread points evenly over a sphere (a "Fibonacci sphere").
function createParticles() {
  const positions = new Float32Array(PARTICLE_COUNT * 3)
  const seeds = new Float32Array(PARTICLE_COUNT * 4)
  const goldenAngle = Math.PI * (3 - Math.sqrt(5))

  for (let i = 0; i < PARTICLE_COUNT; i++) {
    const y = 1 - (2 * (i + 0.5)) / PARTICLE_COUNT
    const radius = Math.sqrt(1 - y * y)
    const angle = i * goldenAngle
    positions.set([Math.cos(angle) * radius, y, Math.sin(angle) * radius], i * 3)
    seeds.set([Math.random(), Math.random(), Math.random(), Math.random()], i * 4)
  }

  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3))
  geometry.setAttribute('aSeed', new THREE.BufferAttribute(seeds, 4))
  return geometry
}

// Move `current` towards `target`. A smaller `seconds` means faster.
// Using the frame time makes it behave the same at 30, 60 or 144 fps.
function approach(current, target, dt, seconds) {
  return current + (target - current) * (1 - Math.exp(-dt / seconds))
}

// Levels jump up quickly and fall back slowly, so the orb does not jitter.
function followLevel(current, target, dt) {
  return approach(current, target, dt, target > current ? 0.04 : 0.16)
}

function startOrb(container, stateRef, liveRef) {
  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: false })
  renderer.setClearColor(0x000000, 0)
  container.appendChild(renderer.domElement)

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(FIELD_OF_VIEW, 1, 0.1, 100)
  const tanHalfFov = Math.tan(THREE.MathUtils.degToRad(FIELD_OF_VIEW / 2))

  // Colours are kept as plain sRGB numbers so blending between them looks even.
  const stateColors = STATES.map((s) => new THREE.Color().setStyle(s.color, THREE.LinearSRGBColorSpace))

  const uniforms = {
    uTime: { value: 0 },
    uSpin: { value: 0 },
    uMic: { value: 0 },
    uSpeech: { value: 0 },
    uWakeAge: { value: 10 },
    uErrorAge: { value: 10 },
    uWeights: { value: STATES.map((_, i) => (i === 0 ? 1 : 0)) },
    uToolTarget: { value: new THREE.Vector3(1, 1, 0) },
    uPointSize: { value: 0.021 },
    uPixelHeight: { value: 1 },
    uTanHalfFov: { value: tanHalfFov },
    uColor: { value: stateColors[0].clone() },
    uBrightness: { value: STATES[0].brightness }
  }

  const geometry = createParticles()
  const material = new THREE.ShaderMaterial({
    uniforms,
    vertexShader,
    fragmentShader,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending
  })
  const points = new THREE.Points(geometry, material)
  points.frustumCulled = false // the shader moves points, so Three can't know the bounds
  scene.add(points)

  let pixelRatio = 0

  function resize() {
    const width = Math.max(1, container.clientWidth)
    const height = Math.max(1, container.clientHeight)
    pixelRatio = window.devicePixelRatio
    renderer.setPixelRatio(Math.min(pixelRatio, 2))
    renderer.setSize(width, height)

    // Pull the camera back far enough that the orb fits the narrower side.
    camera.aspect = width / height
    const distance = ORB_ROOM / (tanHalfFov * Math.min(1, camera.aspect))
    camera.position.set(0, 0, distance)
    camera.updateProjectionMatrix()

    uniforms.uPixelHeight.value = renderer.domElement.height
    // Slightly bigger dots in small windows so the orb stays solid.
    const shortSide = Math.min(width, height)
    uniforms.uPointSize.value = 0.021 * THREE.MathUtils.clamp(Math.sqrt(420 / shortSide), 0.8, 1.25)

    // Turn the tool icon's screen position into a point in the 3D scene.
    const halfHeight = tanHalfFov * distance
    uniforms.uToolTarget.value.set(
      TOOL_ANCHOR.x * halfHeight * camera.aspect,
      TOOL_ANCHOR.y * halfHeight,
      0
    )
  }

  const observer = new ResizeObserver(resize)
  observer.observe(container)
  resize()

  // State blending uses two steps per state: `leading` moves towards the target,
  // and the visible weight follows `leading`. This gives a soft start as well as
  // a soft finish. Both sets of weights always add up to 1.
  const leading = [...uniforms.uWeights.value]
  const weights = uniforms.uWeights.value
  let currentState = 0
  let micLevel = 0
  let speechLevel = 0

  let previousTime = performance.now()
  let frames = 0
  let fpsSince = previousTime
  let frameRequest = 0

  function frame(now) {
    frameRequest = requestAnimationFrame(frame)

    // After the window was hidden, don't jump ahead by many seconds.
    const dt = Math.min(0.05, Math.max(0, (now - previousTime) / 1000))
    previousTime = now

    if (window.devicePixelRatio !== pixelRatio) resize() // moved to another monitor

    const wanted = stateIndex(stateRef.current)
    if (wanted !== currentState) {
      currentState = wanted
      if (STATES[wanted].id === 'waking') uniforms.uWakeAge.value = 0
      if (STATES[wanted].id === 'error') uniforms.uErrorAge.value = 0
    }

    const stepTime = STATES[currentState].blend / 4
    for (let i = 0; i < STATES.length; i++) {
      leading[i] = approach(leading[i], i === currentState ? 1 : 0, dt, stepTime)
      weights[i] = approach(weights[i], leading[i], dt, stepTime)
    }

    // Colour and brightness are mixed with the same weights as the shape.
    const color = uniforms.uColor.value.setRGB(0, 0, 0)
    let brightness = 0
    for (let i = 0; i < STATES.length; i++) {
      color.r += stateColors[i].r * weights[i]
      color.g += stateColors[i].g * weights[i]
      color.b += stateColors[i].b * weights[i]
      brightness += STATES[i].brightness * weights[i]
    }

    // If levels stop arriving, treat them as silence.
    const live = liveRef.current
    const fresh = now - live.levelsAt < 250
    micLevel = followLevel(micLevel, fresh ? live.mic : 0, dt)
    speechLevel = followLevel(speechLevel, fresh ? live.speech : 0, dt)

    uniforms.uMic.value = micLevel
    uniforms.uSpeech.value = speechLevel
    uniforms.uBrightness.value = brightness + speechLevel * 0.2 * weights[stateIndex('speaking')]
    uniforms.uTime.value += dt
    uniforms.uWakeAge.value += dt
    uniforms.uErrorAge.value += dt

    // The spin angle is added up bit by bit. (Doing time * speed in the shader
    // would make the rings jump every time the speed changed.)
    const tokenSpeed = Math.min(1, live.tokenRate / 500)
    uniforms.uSpin.value = (uniforms.uSpin.value + dt * (0.9 + tokenSpeed * 3.6)) % (TAU * 4)

    renderer.render(scene, camera)

    frames += 1
    if (now - fpsSince >= 500) {
      live.fps = Math.round((frames * 1000) / (now - fpsSince))
      frames = 0
      fpsSince = now
    }
  }

  frameRequest = requestAnimationFrame(frame)

  return function stopOrb() {
    cancelAnimationFrame(frameRequest)
    observer.disconnect()
    geometry.dispose()
    material.dispose()
    renderer.dispose()
    renderer.forceContextLoss()
    renderer.domElement.remove()
  }
}

export default function Orb({ state, liveRef }) {
  const containerRef = useRef(null)
  const stateRef = useRef(state)
  const [failed, setFailed] = useState(false)

  stateRef.current = state

  useEffect(() => {
    try {
      return startOrb(containerRef.current, stateRef, liveRef)
    } catch (error) {
      console.error('Could not start the 3D orb:', error)
      setFailed(true)
      return undefined
    }
  }, [liveRef])

  return (
    <div className="orb-canvas" ref={containerRef}>
      {failed && <p className="orb-failed">The 3D orb needs WebGL, which is not available.</p>}
    </div>
  )
}
