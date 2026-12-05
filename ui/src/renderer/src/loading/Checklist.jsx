// The real startup steps. A tick appears only when the backend says that step is done.

const MARKS = {
  ok: 'M8 12.5l2.7 2.7L16 9.5',
  warn: 'M12 7.5v6 M12 16.5h.01',
  failed: 'M8.5 8.5l7 7 M15.5 8.5l-7 7',
  running: '',
  pending: ''
}

export default function Checklist({ steps }) {
  return (
    <ul className="checklist">
      {steps.map((step) => (
        <li key={step.id} className={`step ${step.status}`}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <circle cx="12" cy="12" r="10" />
            <path d={MARKS[step.status]} />
          </svg>
          <span className="step-text">
            {step.label}
            <span className="sr-only">: {step.status}</span>
            {step.reason && <small>{step.reason}</small>}
          </span>
        </li>
      ))}
    </ul>
  )
}
