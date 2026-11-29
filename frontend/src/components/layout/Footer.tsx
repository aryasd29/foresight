import { useLoadedLane } from '../../state/LaneContext'
import { Icon } from '../ui/Icon'

export function Footer() {
  const { open, state } = useLoadedLane()
  return (
    <footer className="footer">
      <span>Foresight prototype for Tek-Qubit 2026. The dealership data is synthetic. Forecasts use {state.forecast.runs.toLocaleString()} simulated days.</span>
      <button className="link-btn" onClick={() => open({ kind: 'shortcuts' })}><Icon name="keyboard" size={16} />Keyboard shortcuts</button>
    </footer>
  )
}
