// The orb states, in one place.
//
// The ORDER matters: a state's position in this list is the number the shader
// uses for it (see shaders.js), and keys 1-9 in demo mode follow it too.
//
//   color      - colour of the rings and label (and of the orb, unless `orb` is given)
//   orb        - particle colour, where the glow would otherwise change it: overlapping
//                particles add up, which turns amber into yellow
//   color2     - second colour some particles blend towards (swirl, ripples)
//   brightness - how strongly the particles glow
//   blend      - roughly how many seconds it takes to fade into this state
//
// Amber is used for ONE thing only: "waiting for your yes or no".

export const STATES = [
  { id: 'sleeping', label: 'Sleeping', color: '#2a49c4', color2: '#2a49c4', brightness: 0.82, blend: 0.5 },
  { id: 'waking', label: 'Waking', color: '#dcfaff', color2: '#5fe6ff', brightness: 1.3, blend: 0.2 },
  { id: 'listening', label: 'Listening', color: '#1fd8f5', color2: '#1fd8f5', brightness: 1.0, blend: 0.5 },
  { id: 'thinking', label: 'Thinking', color: '#8552ff', color2: '#ee3fd0', brightness: 1.05, blend: 0.5 },
  { id: 'tool', label: 'Using tool', color: '#5468ff', color2: '#8f86ff', brightness: 1.05, blend: 0.5 },
  { id: 'speaking', label: 'Speaking', color: '#18d6b0', color2: '#f2fffd', brightness: 1.0, blend: 0.5 },
  { id: 'approval', label: 'Waiting for yes / no', color: '#ffb000', orb: '#e56f00', color2: '#ffb83d', brightness: 1.05, blend: 0.5 },
  { id: 'error', label: 'Error', color: '#ff2f4d', color2: '#ff2f4d', brightness: 1.1, blend: 0.3 },
  { id: 'alarm', label: 'Alarm', color: '#ff6a1a', orb: '#f23a00', color2: '#ff7a2d', brightness: 1.15, blend: 0.5 }
]

export const STATE_IDS = STATES.map((state) => state.id)

export function stateIndex(id) {
  const index = STATE_IDS.indexOf(id)
  return index === -1 ? 0 : index
}

// Where the tool icon sits inside the orb area, in screen coordinates from
// -1 to 1 (x: left to right, y: bottom to top). The particle stream flies here.
export const TOOL_ANCHOR = { x: 0.7, y: 0.68 }

// Frames per second the orb is drawn at.
export const FPS_AWAKE = 60
export const FPS_ASLEEP = 18
export const FPS_REDUCED = 30

export const PARTICLES = 20000
export const PARTICLES_REDUCED = 8000
