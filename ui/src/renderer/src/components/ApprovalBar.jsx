// The on-screen "yes" for risky actions, and the answers to a typed request's question
// ("Morning" / "Evening"). No button is focused by default, so pressing Enter or Space by
// accident cannot approve or choose anything.

// Approve / Cancel, or one button per choice and Cancel.
export function AnswerButtons({ approval, disabled, onAnswer, onChoose }) {
  const choices = approval.choices ?? []
  return (
    <>
      {choices.length > 0 ? (
        choices.map((choice) => (
          <button
            key={choice.value}
            type="button"
            disabled={disabled}
            onClick={() => onChoose(approval.id, choice.value)}
          >
            {choice.label}
          </button>
        ))
      ) : (
        <button
          type="button"
          className="approve"
          disabled={disabled}
          onClick={() => onAnswer(approval.id, true)}
        >
          Approve
        </button>
      )}
      <button
        type="button"
        className="cancel"
        disabled={disabled}
        onClick={() => onAnswer(approval.id, false)}
      >
        Cancel
      </button>
    </>
  )
}

export default function ApprovalBar({ waiting, onAnswer, onChoose }) {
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
        <AnswerButtons approval={approval} disabled={sending} onAnswer={onAnswer} onChoose={onChoose} />
      </div>
      {waiting.length > 1 && <span className="approval-more">{waiting.length - 1} more waiting</span>}
    </section>
  )
}
