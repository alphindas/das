// A reminder, timer or alarm that is ringing, with Stop and Snooze. (Saying the wake word
// also stops it.) The text is shown as plain text.

const TITLES = { alarm: 'Alarm', timer: 'Timer', reminder: 'Reminder' }

export default function AlertBar({ alert, onAction }) {
  if (!alert) return null

  return (
    <section className="approval-bar alert-bar" key={alert.id}>
      <p className="approval-text">{alert.text || TITLES[alert.kind]}</p>
      <div className="approval-buttons">
        <button type="button" className="approve" onClick={() => onAction(alert.id, 'stop')}>
          Stop
        </button>
        <button type="button" className="cancel" onClick={() => onAction(alert.id, 'snooze')}>
          Snooze 10 min
        </button>
      </div>
    </section>
  )
}
