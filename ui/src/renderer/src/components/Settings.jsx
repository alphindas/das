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
