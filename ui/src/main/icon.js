// Draws the tray/window icon in code (a small glowing dot), so there is no
// image file to keep in the repo.

import { nativeImage } from 'electron'

export function createDasIcon(size = 32) {
  const pixels = Buffer.alloc(size * size * 4)
  const centre = (size - 1) / 2

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      const distance = Math.hypot(x - centre, y - centre) / (size / 2)
      const core = distance < 0.5 ? 1 : 0
      const glow = Math.max(0, 1 - distance) * 1.4
      const alpha = Math.min(1, Math.max(core, glow))

      // Windows expects blue, green, red, alpha, with colour already multiplied by alpha.
      const i = (y * size + x) * 4
      pixels[i] = Math.round(238 * alpha)
      pixels[i + 1] = Math.round(211 * alpha)
      pixels[i + 2] = Math.round((core ? 120 : 34) * alpha)
      pixels[i + 3] = Math.round(255 * alpha)
    }
  }

  return nativeImage.createFromBitmap(pixels, { width: size, height: size })
}
