import { defineConfig } from 'electron-vite'
import react from '@vitejs/plugin-react'

// Content Security Policy: what the UI page is allowed to load and talk to.
// The only network address it may reach is the local DAS backend.
// In dev mode, Vite's hot reload needs one inline script, so we allow that in dev only.
function contentSecurityPolicy() {
  return {
    name: 'das-csp',
    transformIndexHtml(html, context) {
      const isDevServer = Boolean(context.server)
      const scriptSrc = isDevServer ? "'self' 'unsafe-inline'" : "'self'"
      const policy = [
        "default-src 'self'",
        `script-src ${scriptSrc}`,
        "style-src 'self' 'unsafe-inline'",
        "font-src 'self'",
        "img-src 'self' data:",
        "connect-src 'self' ws://127.0.0.1:8765"
      ].join('; ')
      return html.replace('__CSP__', policy)
    }
  }
}

export default defineConfig({
  main: {},
  preload: {},
  renderer: {
    // Fixed port: the backend only accepts this exact Origin in dev mode.
    server: { port: 5173, strictPort: true },
    plugins: [react(), contentSecurityPolicy()]
  }
})
