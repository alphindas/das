// A small "bloom" for a 4 GB GPU, with no extra library:
//   1. draw the particles again into a half-size image
//   2. blur it across, then down, in an even smaller image
//   3. add the blurred image on top of the sharp one
// While asleep the blur images are smaller still and the glow is weaker.

import * as THREE from 'three'
import { glowVertexShader, blurFragmentShader, glowFragmentShader } from './shaders'

const AWAKE = { blurDivide: 4, strength: 0.85 }
const ASLEEP = { blurDivide: 8, strength: 0.45 }

function target() {
  return new THREE.WebGLRenderTarget(1, 1, { depthBuffer: false, stencilBuffer: false })
}

export function createGlow(renderer) {
  const source = target() // the particles, half size
  const across = target()
  const down = target()
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1)
  const scene = new THREE.Scene()
  const quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2))
  quad.frustumCulled = false
  scene.add(quad)

  const blur = new THREE.ShaderMaterial({
    uniforms: { uImage: { value: null }, uStep: { value: new THREE.Vector2() } },
    vertexShader: glowVertexShader,
    fragmentShader: blurFragmentShader,
    depthTest: false,
    depthWrite: false
  })
  const add = new THREE.ShaderMaterial({
    uniforms: { uImage: { value: down.texture }, uStrength: { value: AWAKE.strength } },
    vertexShader: glowVertexShader,
    fragmentShader: glowFragmentShader,
    transparent: true,
    depthTest: false,
    depthWrite: false,
    blending: THREE.CustomBlending,
    blendSrc: THREE.OneFactor,
    blendDst: THREE.OneFactor
  })

  let sizeKey = ''

  function resize(width, height, asleep) {
    const { blurDivide } = asleep ? ASLEEP : AWAKE
    const key = `${width}x${height}/${blurDivide}`
    if (key === sizeKey) return
    sizeKey = key
    source.setSize(Math.max(1, width >> 1), Math.max(1, height >> 1))
    for (const image of [across, down]) {
      image.setSize(Math.max(1, Math.round(width / blurDivide)), Math.max(1, Math.round(height / blurDivide)))
    }
  }

  function pass(material, into) {
    quad.material = material
    renderer.setRenderTarget(into)
    renderer.render(scene, camera)
  }

  // drawParticles(heightInPixels): draw the particle scene into the current render target.
  function render(drawParticles, width, height, asleep) {
    resize(width, height, asleep)
    add.uniforms.uStrength.value = (asleep ? ASLEEP : AWAKE).strength

    renderer.setRenderTarget(source)
    drawParticles(source.height)

    blur.uniforms.uImage.value = source.texture
    blur.uniforms.uStep.value.set(1 / across.width, 0)
    pass(blur, across)
    blur.uniforms.uImage.value = across.texture
    blur.uniforms.uStep.value.set(0, 1 / down.height)
    pass(blur, down)

    renderer.setRenderTarget(null)
    drawParticles(height)
    renderer.autoClear = false // keep the sharp particles, add the glow on top
    quad.material = add
    renderer.render(scene, camera)
    renderer.autoClear = true
  }

  function dispose() {
    source.dispose()
    across.dispose()
    down.dispose()
    quad.geometry.dispose()
    blur.dispose()
    add.dispose()
  }

  return { render, dispose }
}
