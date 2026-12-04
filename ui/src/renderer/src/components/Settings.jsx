// Settings. The desktop ones work now. The voice ones need the Phase 2 backend.

function Toggle({ label, hint, checked, disabled, onChange }) {
  return (
    <label className={disabled ? 'setting disabled' : 'setting'}>
      <span>
        {label}
        {hint && <small>{hint}</small>}
      </span>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(event) => onChange(event.target.checked)}
      />
    </label>
  )
}

function ComingLater({ label, children }) {
  return (
    <label className="setting disabled">
      <span>{label}</span>
      {children}
    </label>
  )
}

const HOTKEY_CHOICES = [
  ['Control+Alt+Space', 'Ctrl + Alt + Space'],
  ['Control+Alt+Shift+Space', 'Ctrl + Alt + Shift + Space'],
  ['Control+Alt+Enter', 'Ctrl + Alt + Enter'],
  ['off', 'Off']
]

export default function Settings({ settings, onClose }) {
  const set = (key) => (value) => window.das.setSetting(key, value)

  return (
    <aside className="side-panel">
      <div className="panel-header">
        <strong>Settings</strong>
        <span className="spacer" />
        <button type="button" className="text-button" onClick={onClose}>
          Close
        </button>
      </div>

      <div className="panel-body">
        <section className="panel-section">
          <h2>App</h2>
          <Toggle
            label="Demo mode"
            hint="Fake data. Nothing is sent anywhere."
            checked={settings.demo}
            onChange={set('demo')}
          />
          <Toggle label="Always on top" checked={settings.alwaysOnTop} onChange={set('alwaysOnTop')} />
          <Toggle
            label="Pop up when DAS wakes"
            hint="Shows the window without taking the keyboard, then hides it again."
            checked={settings.showOnWake}
            onChange={set('showOnWake')}
          />
          <Toggle
            label="Start with Windows"
            hint={
              settings.autoStartAvailable
                ? 'Starts DAS in the tray when you log in to Windows.'
                : 'Run "npm run build" once to enable this.'
            }
            checked={settings.autoStart}
            disabled={!settings.autoStartAvailable && !settings.autoStart}
            onChange={set('autoStart')}
          />
        </section>

        <section className="panel-section">
          <h2>Conversation</h2>
          <Toggle
            label="Keep listening after a reply"
            hint="After the wake word you can go on talking. Say “thank you” to finish."
            checked={settings.conversation}
            onChange={set('conversation')}
          />
        </section>

        <section className="panel-section">
          <h2>Typing</h2>
          <label className="setting">
            <span>
              Hotkey
              <small>
                {settings.hotkeyOk
                  ? 'Opens DAS with the cursor in the text box. Esc hides it.'
                  : 'Another program has this key. Pick another one.'}
              </small>
            </span>
            <select value={settings.hotkey} onChange={(event) => set('hotkey')(event.target.value)}>
              {HOTKEY_CHOICES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <Toggle
            label="Speak replies to typed requests"
            hint="Off: typed requests are answered on screen only."
            checked={settings.speakTyped}
            onChange={set('speakTyped')}
          />
        </section>

        <section className="panel-section">
          <h2>Voice (needs the Phase 2 backend)</h2>
          <ComingLater label="Wake sensitivity">
            <input type="range" disabled defaultValue={50} />
          </ComingLater>
          <ComingLater label="Voice">
            <select disabled>
              <option>shubh</option>
            </select>
          </ComingLater>
          <ComingLater label="Language">
            <select disabled>
              <option>Auto (English / Malayalam)</option>
            </select>
          </ComingLater>
          <ComingLater label="Microphone">
            <select disabled>
              <option>System default</option>
            </select>
          </ComingLater>
        </section>
      </div>
    </aside>
  )
}
