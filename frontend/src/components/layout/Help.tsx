import { ATTENTION_AT, LATE_AT, WATCH_AT } from '../../lib/risk'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'
import { Dialog } from '../ui/Overlay'
import { keysFor } from './Shortcuts'

export const INTRO_EVENT = 'foresight-intro-reset'

/** The guide: how the forecast works, what each number means, and the keyboard shortcuts. */
export function HelpDialog() {
  const { close, state } = useLoadedLane()
  const { can } = useAuth()
  const all = can('view_all')  // a technician's help leaves out the screens they don't have
  const runs = state.forecast.runs.toLocaleString()
  const showIntro = () => {
    try { Object.keys(localStorage).filter(k => k.startsWith('foresight-intro-')).forEach(k => localStorage.removeItem(k)) } catch { /* private mode */ }
    window.dispatchEvent(new Event(INTRO_EVENT))
    close()
  }
  return (
    <Dialog title="Help" onClose={close} wide>
      <section className="help-section">
        <h3 data-autofocus tabIndex={-1}>How Foresight works</h3>
        <ol className="help-steps">
          <li><b>It learns from history.</b> Past repair orders show how long each technician really takes on each job, and how reliable each parts supplier is.</li>
          <li><b>It forecasts the rest of today.</b> The day is simulated {runs} times. A car that misses its promised time in 300 of them has a 30% chance of being late.</li>
          <li><b>It suggests fixes, you approve them.</b> Moving a car to another bay, re-ordering a queue or pulling a part from the sister store. Nothing changes until a service manager applies it.</li>
        </ol>
      </section>

      <section className="help-section">
        <h3>Reading the screen</h3>
        <dl className="glossary">
          <div><dt><i className="lamp lamp-ok" />On track</dt><dd>Less than a {WATCH_AT * 100}% chance of missing the promised time.</dd></div>
          <div><dt><i className="lamp lamp-watch" />Some risk</dt><dd>A {WATCH_AT * 100}–{LATE_AT * 100}% chance. Worth keeping an eye on.</dd></div>
          <div><dt><i className="lamp lamp-late" />Likely late</dt><dd>More than a {LATE_AT * 100}% chance. Act now or warn the customer.</dd></div>
          {all && <><div><dt>Service lanes</dt><dd>One row per technician's bay, 8 AM to 7 PM. Each block is a car, placed where the forecast expects it to be worked on. The shaded end of a row is after that technician's shift.</dd></div>
          <div><dt>Chance all cars are on time</dt><dd>The share of simulated days in which every car is ready by its promised time.</dd></div>
          <div><dt>Cars at risk</dt><dd>Cars with a {ATTENTION_AT * 100}% or higher chance of being late. Each is listed under <b>At risk</b> with the reason and a suggested fix.</dd></div>
          <div><dt>Expected late cars</dt><dd>The average number of cars that miss their promised time. 0.6 means probably none, possibly one.</dd></div>
          <div><dt>Bay hours waiting on parts</dt><dd>Hours a car is expected to sit in a bay waiting for a part, so nobody else can use the bay.</dd></div></>}
          <div><dt>Likely ready · 80% sure by</dt><dd>Half the simulated days finish the car by the first time; eight in ten by the second.</dd></div>
          <div><dt>Workshop time</dt><dd>The Workshop time clock at the top of every page is simulated. {all ? <><b>+15 min</b> and <b>+1 hr</b> move the day forward so you can watch jobs finish and the forecast change.</> : 'Your service manager moves it forward.'}</dd></div>
          {all && <div><dt>Fix problems automatically</dt><dd>When on, reporting a problem re-plans the day straight away and messages any customer whose car is now likely to be late. When off, you get suggestions to apply yourself.</dd></div>}
        </dl>
      </section>

      <section className="help-section">
        <h3>Keyboard shortcuts</h3>
        <dl className="keys">
          {keysFor(can).map(([k, what]) => <div key={k}><dt><kbd>{k}</kbd></dt><dd>{what}</dd></div>)}
        </dl>
      </section>
      <p className="form-note"><button className="link-btn" onClick={showIntro}>Show the getting-started tips again</button></p>
    </Dialog>
  )
}
