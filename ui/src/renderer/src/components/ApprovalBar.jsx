// The on-screen "yes" for risky actions. Neither button is focused by default,
// so pressing Enter or Space by accident cannot approve anything.

export default function ApprovalBar({ waiting, onAnswer }) {
  const approval = waiting[0] // oldest first
  if (!approval) return null

  const sending = approval.status === 'sending'

  return (
    <section className="approval-bar" key={approval.id}>
      <p className="approval-text">{approval.text}</p>
      {approval.details && (
        // The full email / event, as plain text (React escapes it). Lines that start
        // with the warning sign are shown in red.
        <div className="approval-details" tabIndex={0}>
          {approval.details.split('\n').map((line, i) => (
            <div key={i} className={line.startsWith('⚠') ? 'approval-warning' : undefined}>
              {line || ' '}
            </div>
          ))}
        </div>
      )}
      <div className="approval-buttons">
        <button
          type="button"
          className="approve"
          disabled={sending}
          onClick={() => onAnswer(approval.id, true)}
        >
          Approve
        </button>
        <button
          type="button"
          className="cancel"
          disabled={sending}
          onClick={() => onAnswer(approval.id, false)}
        >
          Cancel
        </button>
      </div>
      {waiting.length > 1 && <span className="approval-more">{waiting.length - 1} more waiting</span>}
    </section>
  )
}
