// The orb states from CLAUDE.md, in one place.
//
// The ORDER matters: a state's position in this list is the number the shader
// uses for it (see shaders.js), and keys 1-8 in demo mode follow it too.
//
//   color      - orb colour
//   brightness - how strongly the particles glow
//   blend      - roughly how many seconds it takes to fade into this state

export const STATES = [
  { id: 'sleeping', label: 'Sleeping', color: '#3560f0', brightness: 1.05, blend: 1.4 },
  { id: 'waking', label: 'Waking', color: '#eef4ff', brightness: 1.25, blend: 0.22 },
  { id: 'listening', label: 'Listening', color: '#1fd8f5', brightness: 1.0, blend: 0.65 },
  { id: 'thinking', label: 'Thinking', color: '#8f5cff', brightness: 1.05, blend: 0.9 },
  { id: 'tool', label: 'Using tool', color: '#ffb21f', brightness: 1.0, blend: 0.8 },
  { id: 'speaking', label: 'Speaking', color: '#22e0a6', brightness: 1.0, blend: 0.7 },
  { id: 'approval', label: 'Waiting for OK', color: '#ff6410', brightness: 1.15, blend: 0.7 },
  { id: 'error', label: 'Error', color: '#ff3350', brightness: 1.05, blend: 0.3 }
]

export const STATE_IDS = STATES.map((state) => state.id)

export function stateIndex(id) {
  const index = STATE_IDS.indexOf(id)
  return index === -1 ? 0 : index
}

// Where the tool icon sits inside the orb area, in screen coordinates from
// -1 to 1 (x: left to right, y: bottom to top). The particle stream flies here.
export const TOOL_ANCHOR = { x: 0.7, y: 0.68 }
