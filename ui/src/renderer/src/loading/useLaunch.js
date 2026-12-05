// Where we are with the loading screen: 'loading' → 'leaving' (fading out) → 'over'.
// It shows once, when the app starts. Not on wake, not in demo mode, and not when
// Windows started DAS hidden in the tray.

import { useEffect, useRef, useState } from 'react'
import { MIN_SHOW_MILLISECONDS, mayLeave } from './view'

const LEAVE_MILLISECONDS = 1200
// A DAS that was already running may be an older one that sends no start-up steps.
const NO_STEPS_MILLISECONDS = 3000

export default function useLaunch({ settings, startup, status, orbState, ringing, waiting, onLeave }) {
  const [launch, setLaunch] = useState('loading')
  const [minTimeOver, setMinTimeOver] = useState(false)
  const leaveRef = useRef(onLeave)
  leaveRef.current = onLeave
  const ready = Boolean(settings)

  useEffect(() => {
    if (settings && (settings.demo || settings.startedHidden)) setLaunch('over')
  }, [settings])

  useEffect(() => {
    if (!ready) return undefined
    const timer = setTimeout(() => setMinTimeOver(true), MIN_SHOW_MILLISECONDS)
    return () => clearTimeout(timer)
  }, [ready])

  useEffect(() => {
    if (launch !== 'loading' || status !== 'online' || startup) return undefined
    const timer = setTimeout(() => setLaunch('over'), NO_STEPS_MILLISECONDS)
    return () => clearTimeout(timer)
  }, [launch, status, startup])

  const leave = mayLeave({ done: startup?.done === true, minTimeOver, orbState, ringing, waiting })

  useEffect(() => {
    if (ready && launch === 'loading' && leave) {
      setLaunch('leaving')
      leaveRef.current()
    }
  }, [ready, launch, leave])

  useEffect(() => {
    if (launch !== 'leaving') return undefined
    const timer = setTimeout(() => setLaunch('over'), LEAVE_MILLISECONDS)
    return () => clearTimeout(timer)
  }, [launch])

  return launch
}
