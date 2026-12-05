// The rings around the orb, and the state written along the top as text.
// Each turning ring is its own SVG, so the GPU only rotates a ready-made picture
// (orb/ambient.js turns them).
//
// The viewBox is 200 x 200 and fits the shorter side of the orb area, the same rule
// the camera uses, so the orb (radius about 59 here) always sits inside the rings.

import { STATES, stateIndex } from '../orb/states'

export function stateLabel(state, tool) {
  const label = STATES[stateIndex(state)].label
  // The tool's NAME only (mail, browser, ...), never what it was asked to do.
  return state === 'tool' && tool ? `${label} · ${tool}` : label
}

function Ring({ r, className, dash }) {
  return <circle className={`ring ${className}`} r={r} pathLength="360" strokeDasharray={dash} />
}

// turn: seconds for one turn (negative = backwards), busy: while thinking (see orb/ambient.js)
function Layer({ className = '', turn, busy, children }) {
  return (
    <svg
      className={`ring-layer ${turn ? 'ring-turn' : ''} ${className}`}
      viewBox="-100 -100 200 200"
      aria-hidden="true"
      data-turn={turn}
      data-busy={busy}
    >
      {children}
    </svg>
  )
}

export default function OrbRings({ state, tool, label = true }) {
  const text = stateLabel(state, tool).toUpperCase()

  return (
    <div className="orb-rings">
      {/* the two beams that leave the rings left and right */}
      <Layer className="beams">
        <path d="M -150 0 H -99 M 99 0 H 150" />
        <circle cx="-99" cy="0" r="1.4" />
        <circle cx="99" cy="0" r="1.4" />
      </Layer>
      <Layer className="ring-slow" turn={60}>
        <Ring r="97.5" className="faint" dash="34 6 2 6 70 12 2 12 40 8" />
      </Layer>
      <Layer>
        {/* these two are "drawn" during the start-up animation */}
        <Ring r="79" className="draw" dash="360" />
        <Ring r="65" className="faint draw" dash="360" />
        <Ring r="76" className="ticks" dash="0.5 3.5" />
      </Layer>
      <Layer className="ring-forward" turn={34} busy={6}>
        <Ring r="83" className="bright" dash="42 78 18 102 30 90" />
      </Layer>
      <Layer className="ring-backward" turn={-46} busy={-8}>
        <Ring r="72" className="bright thin" dash="70 50 12 108 24 96" />
      </Layer>
      {label && (
        <svg className="ring-layer" viewBox="-100 -100 200 200" role="img" aria-label={text}>
          <path id="ring-label-path" d="M -88.5 0 A 88.5 88.5 0 0 1 88.5 0" fill="none" stroke="none" />
          <text className="ring-label">
            <textPath href="#ring-label-path" startOffset="50%" textAnchor="middle">
              {`•  ${text}  •`}
            </textPath>
          </text>
        </svg>
      )}
    </div>
  )
}
