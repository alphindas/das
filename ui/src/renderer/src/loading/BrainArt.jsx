// A line drawing of a brain for the loading screen: one half, drawn twice (mirrored).

const OUTLINE =
  'M48 13 C42 6 30 8 27 16 C18 15 11 24 14 32 C6 37 5 51 13 56 C9 66 18 76 29 73 C31 82 43 86 48 79 Z'
const FOLDS = [
  'M27 16 C27 23 33 25 38 22 C43 19 45 24 48 24',
  'M14 32 C21 29 24 35 30 34 C35 33 34 26 41 29',
  'M13 56 C19 52 18 45 25 44 C32 43 31 51 38 49 C43 47 40 40 48 40',
  'M29 73 C27 66 31 61 36 63 C42 65 43 59 48 58',
  'M22 60 C26 55 32 58 33 54 M20 40 C17 44 20 47 18 50',
  'M33 15 C37 13 38 17 42 15 M35 40 C33 37 37 35 40 37 M38 73 C41 70 38 68 43 67'
]

function Half() {
  return (
    <>
      <path d={OUTLINE} />
      {FOLDS.map((d) => (
        <path key={d} className="fold" d={d} />
      ))}
    </>
  )
}

export default function BrainArt() {
  return (
    <svg className="brain-art" viewBox="0 0 100 100" aria-hidden="true">
      <Half />
      <g transform="matrix(-1 0 0 1 100 0)">
        <Half />
      </g>
      <path d="M44 83 C45 88 46 91 45 96 M56 83 C55 88 54 91 55 96" />
    </svg>
  )
}
