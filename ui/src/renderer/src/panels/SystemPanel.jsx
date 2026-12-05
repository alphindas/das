// CPU, memory, battery, Wi-Fi, Bluetooth and network traffic of this PC.

import Panel, { Bar, Icon, ICONS } from './Panel'
import AnimatedNumber from './AnimatedNumber'
import Sparkline from './Sparkline'
import { DASH, percent, rate } from './format'

function Meter({ icon, name, value, animate, note }) {
  return (
    <div className="meter">
      <Icon path={ICONS[icon]} size={30} />
      <div className="meter-body">
        <div className="meter-line">
          <span>
            {name}
            {note && <small> {note}</small>}
          </span>
          <strong className="key-number">
            <AnimatedNumber value={value} format={percent} animate={animate} />
          </strong>
        </div>
        <Bar value={value} />
      </div>
    </div>
  )
}

function radioText(on, connected) {
  if (on === false) return 'Off'
  if (connected === true) return 'Connected'
  if (connected === false) return on === true ? 'Not connected' : DASH
  return on === true ? 'On' : DASH
}

function Radio({ icon, name, text, good }) {
  return (
    <div className="radio">
      <Icon path={ICONS[icon]} size={24} />
      <span>
        {name}
        <small>
          {text}
          {good && <i className="dot good" />}
        </small>
      </span>
    </div>
  )
}

export default function SystemPanel({ system, history, animate }) {
  const battery = system?.battery
  // A PC without a battery has no battery row. Before we know, the row shows a dash.
  const showBattery = !system || battery !== null

  return (
    <Panel title="SYSTEM" className="system-panel">
      <Meter icon="cpu" name="CPU" value={system?.cpu} animate={animate} />
      <Meter icon="ram" name="RAM" value={system?.ram} animate={animate} />
      {showBattery && (
        <Meter
          icon="battery"
          name="BATTERY"
          value={battery?.percent}
          animate={animate}
          note={battery?.plugged ? 'plugged in' : ''}
        />
      )}
      <div className="radios">
        <Radio
          icon="wifi"
          name="Wi-Fi"
          text={radioText(system?.wifi_on, system?.wifi_connected)}
          good={system?.wifi_connected === true && system?.wifi_on !== false}
        />
        <Radio icon="bluetooth" name="Bluetooth" text={radioText(system?.bluetooth_on)} />
      </div>
      <div className="network">
        <div className="network-line">
          <span>NETWORK</span>
          <span>↑ {rate(system?.net?.up)}</span>
          <span>↓ {rate(system?.net?.down)}</span>
        </div>
        <Sparkline values={history} smooth={animate} />
      </div>
    </Panel>
  )
}
