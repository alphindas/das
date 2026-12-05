// The particle orb. React only creates and removes it. The animation runs in its
// own loop with plain Three.js, so React does not re-render 60 times a second.
//
// What changes React gives us:  `state` (which state to show), `visible` (stop drawing
//                               while the window is hidden), `loading` (start-up cloud),
//                               `reduced` (fewer particles, no glow, 30 fps)
// What we read every frame:     `liveRef` (mic level, speech level, token rate)
// What we write back:           `liveRef.current.fps`

import { useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { vertexShader, fragmentShader } from './shaders'
import { createGlow } from './glow'
import { createAmbient, breathe } from './ambient'
import {
  STATES,
  TOOL_ANCHOR,
  stateIndex,
  FPS_AWAKE,
  FPS_ASLEEP,
  FPS_REDUCED,
  PARTICLES,
  PARTICLES_REDUCED
} from './states'

const FIELD_OF_VIEW = 45
const ORB_ROOM = 1.7 // how much space around the orb (radius 1) must stay visible
const TAU = Math.PI * 2
const BOOT_SECONDS = 0.7 // particles gather into the orb on wake and start-up
const LOADING_DENSITY = 0.3 // share of particles floating on the loading screen

// Spread points evenly over a sphere (a "Fibonacci sphere").
function createParticles(count) {
  const positions = new Float32Array(count * 3)
  const seeds = new Float32Array(count * 4)
  const goldenAngle = Math.PI * (3 - Math.sqrt(5))

  for (let i = 0; i < count; i++) {
    const y = 1 - (2 * (i + 0.5)) / count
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
// Using the frame time makes it behave the same at 18, 60 or 144 fps.
function approach(current, target, dt, seconds) {
  return current + (target - current) * (1 - Math.exp(-dt / seconds))
}

// Levels jump up quickly and fall back slowly, so the orb does not jitter.
function followLevel(current, target, dt) {
  return approach(current, target, dt, target > current ? 0.04 : 0.16)
}

function startOrb(container, propsRef, liveRef, reduced) {
  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: false })
  renderer.setClearColor(0x000000, 0)
  container.appendChild(renderer.domElement)

  const scene = new THREE.Scene()
  const camera = new THREE.PerspectiveCamera(FIELD_OF_VIEW, 1, 0.1, 100)
  const tanHalfFov = Math.tan(THREE.MathUtils.degToRad(FIELD_OF_VIEW / 2))

  // Colours are kept as plain sRGB numbers so blending between them looks even.
  const toColor = (css) => new THREE.Color().setStyle(css, THREE.LinearSRGBColorSpace)
  const stateColors = STATES.map((s) => toColor(s.orb ?? s.color))
  const secondColors = STATES.map((s) => toColor(s.color2))

  const first = stateIndex(propsRef.current.state)
  const uniforms = {
    uTime: { value: 0 },
    uSpin: { value: 0 },
    uMic: { value: 0 },
    uSpeech: { value: 0 },
    uWakeAge: { value: 10 },
    uErrorAge: { value: 10 },
    uWeights: { value: STATES.map((_, i) => (i === first ? 1 : 0)) },
    uBoot: { value: 0 },
    uDensity: { value: propsRef.current.loading ? LOADING_DENSITY : 1 },
    uToolTarget: { value: new THREE.Vector3(1, 1, 0) },
    uPointSize: { value: 0.021 },
    uPixelHeight: { value: 1 },
    uTanHalfFov: { value: tanHalfFov },
    uColor: { value: stateColors[first].clone() },
    uColor2: { value: secondColors[first].clone() },
    uBrightness: { value: STATES[first].brightness }
  }

  const geometry = createParticles(reduced ? PARTICLES_REDUCED : PARTICLES)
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

  const glow = reduced ? null : createGlow(renderer)
  const ambient = reduced ? null : createAmbient() // rings, dust... move with the orb's frames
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

    // Slightly bigger dots in small windows so the orb stays solid.
    const shortSide = Math.min(width, height)
    const fewer = reduced ? 1.25 : 1
    uniforms.uPointSize.value = 0.021 * fewer * THREE.MathUtils.clamp(Math.sqrt(420 / shortSide), 0.8, 1.25)

    // Turn the tool icon's screen position into a point in the 3D scene.
    const halfHeight = tanHalfFov * distance
    uniforms.uToolTarget.value.set(
      TOOL_ANCHOR.x * halfHeight * camera.aspect,
      TOOL_ANCHOR.y * halfHeight,
      0
    )
  }

  const observer = new ResizeObserver(() => {
    resize()
    wake() // a resized canvas is empty until it is drawn again
  })
  observer.observe(container)
  resize()

  // State blending uses two steps per state: `leading` moves towards the target,
  // and the visible weight follows `leading`. This gives a soft start as well as
  // a soft finish. Both sets of weights always add up to 1.
  const leading = [...uniforms.uWeights.value]
  const weights = uniforms.uWeights.value
  let currentState = first
  let micLevel = 0
  let speechLevel = 0
  let boot = 0 // 0..1, how far the particles have gathered
  let seenBoot = propsRef.current.bootCount

  let previousTime = performance.now()
  let nextDue = previousTime // when the frame cap allows the next frame
  let frames = 0
  let fpsSince = previousTime
  let frameRequest = 0
  let stopped = false

  function drawParticles(heightInPixels) {
    uniforms.uPixelHeight.value = heightInPixels
    renderer.render(scene, camera)
  }

  function wantedFps() {
    if (reduced) return FPS_REDUCED
    const asleep = STATES[currentState].id === 'sleeping' && boot >= 1 && !propsRef.current.loading
    return asleep && weights[currentState] > 0.98 ? FPS_ASLEEP : FPS_AWAKE
  }

  function frame(now) {
    frameRequest = 0
    const props = propsRef.current
    if (!props.visible) return // hidden: no drawing at all until wake() is called
    frameRequest = requestAnimationFrame(frame)

    // The frame cap. Counting from when a frame was DUE (not from when it happened) keeps the
    // average right on 60, 120 and 144 Hz screens.
    const interval = 1000 / (props.loading ? Math.min(30, wantedFps()) : wantedFps())
    if (props.bootCount === seenBoot && now < nextDue - 2) return
    nextDue = Math.max(nextDue + interval, now)

    // After the window was hidden, don't jump ahead by many seconds.
    const dt = Math.min(0.1, Math.max(0, (now - previousTime) / 1000))
    previousTime = now

    if (window.devicePixelRatio !== pixelRatio) resize() // moved to another monitor

    const wanted = stateIndex(props.state)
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
    const color2 = uniforms.uColor2.value.setRGB(0, 0, 0)
    let brightness = 0
    for (let i = 0; i < STATES.length; i++) {
      color.r += stateColors[i].r * weights[i]
      color.g += stateColors[i].g * weights[i]
      color.b += stateColors[i].b * weights[i]
      color2.r += secondColors[i].r * weights[i]
      color2.g += secondColors[i].g * weights[i]
      color2.b += secondColors[i].b * weights[i]
      brightness += STATES[i].brightness * weights[i]
    }

    // If levels stop arriving, treat them as silence.
    const live = liveRef.current
    const fresh = now - live.levelsAt < 250
    micLevel = followLevel(micLevel, fresh ? live.mic : 0, dt)
    speechLevel = followLevel(speechLevel, fresh ? live.speech : 0, dt)

    uniforms.uTime.value += dt
    uniforms.uWakeAge.value += dt
    uniforms.uErrorAge.value += dt
    const time = uniforms.uTime.value

    // Pulses and flickers, each only as strong as its state is showing.
    brightness += speechLevel * 0.2 * weights[stateIndex('speaking')]
    brightness *= 1 + 0.18 * Math.sin(time * 3.6) * weights[stateIndex('approval')]
    brightness *= 1 + 0.3 * Math.sin(time * 7.5) * weights[stateIndex('alarm')]
    if (uniforms.uErrorAge.value < 0.7) {
      const flicker = Math.sin(time * 71) * Math.sin(time * 43) > 0 ? 1 : 0.45
      brightness *= 1 - (1 - flicker) * weights[stateIndex('error')]
    }

    // Start-up and wake: gather the cloud into the orb. This is only drawing; it never
    // delays anything (the backend records on its own).
    if (props.bootCount !== seenBoot) {
      seenBoot = props.bootCount
      boot = 0
    }
    boot = props.loading ? 0 : Math.min(1, boot + dt / BOOT_SECONDS)

    if (props.loading) brightness *= 2 // a few loose particles: brighter, or they vanish

    uniforms.uMic.value = micLevel
    uniforms.uSpeech.value = speechLevel
    uniforms.uBrightness.value = brightness
    uniforms.uBoot.value = boot
    uniforms.uDensity.value = approach(uniforms.uDensity.value, props.loading ? LOADING_DENSITY : 1, dt, 0.2)

    // The spin angle is added up bit by bit. (Doing time * speed in the shader
    // would make the rings jump every time the speed changed.)
    const tokenSpeed = Math.min(1, live.tokenRate / 500)
    uniforms.uSpin.value = (uniforms.uSpin.value + dt * (0.9 + tokenSpeed * 3.6)) % (TAU * 4)

    const id = STATES[currentState].id
    if (props.loading || id !== 'sleeping') ambient?.(dt, id === 'thinking' || id === 'tool')
    if (ambient) breathe(now, id === 'sleeping') // not in reduced effects

    // No glow on the loading screen: it is drawn behind other layers.
    if (glow && !props.loading) {
      const size = renderer.domElement
      const asleep = STATES[currentState].id === 'sleeping'
      glow.render(drawParticles, size.width, size.height, asleep)
    } else {
      renderer.setRenderTarget(null)
      drawParticles(renderer.domElement.height)
    }

    frames += 1
    if (now - fpsSince >= 500) {
      live.fps = Math.round((frames * 1000) / (now - fpsSince))
      frames = 0
      fpsSince = now
    }
  }

  function wake() {
    if (stopped || frameRequest || !propsRef.current.visible) return
    previousTime = performance.now() - 1000 / FPS_ASLEEP
    nextDue = previousTime
    fpsSince = previousTime
    frames = 0
    frameRequest = requestAnimationFrame(frame)
  }

  wake()

  return {
    // The window was shown or hidden.
    setVisible() {
      if (propsRef.current.visible) wake()
      else liveRef.current.fps = 0
    },
    stop() {
      stopped = true
      cancelAnimationFrame(frameRequest)
      observer.disconnect()
      geometry.dispose()
      material.dispose()
      glow?.dispose()
      renderer.dispose()
      renderer.forceContextLoss()
      renderer.domElement.remove()
    }
  }
}

export default function Orb({ state, liveRef, visible = true, loading = false, reduced = false, bootCount = 0 }) {
  const containerRef = useRef(null)
  const propsRef = useRef({})
  const orbRef = useRef(null)
  const [failed, setFailed] = useState(false)

  propsRef.current = { state, visible, loading, bootCount }

  useEffect(() => {
    try {
      orbRef.current = startOrb(containerRef.current, propsRef, liveRef, reduced)
    } catch (error) {
      console.error('Could not start the 3D orb:', error)
      setFailed(true)
      return undefined
    }
    return () => {
      orbRef.current?.stop()
      orbRef.current = null
    }
  }, [liveRef, reduced])

  useEffect(() => orbRef.current?.setVisible(), [visible])

  return (
    <div className="orb-canvas" ref={containerRef}>
      {failed && <p className="orb-failed">The 3D orb needs WebGL, which is not available.</p>}
    </div>
  )
}
