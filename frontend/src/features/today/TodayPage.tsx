import { GettingStarted, type Step } from '../../components/layout/GettingStarted'
import { useAuth } from '../../state/AuthContext'
import { ActivityFeed } from './ActivityFeed'
import { Attention } from './Attention'
import { Cluster } from './Cluster'
import { Lanes } from './Lanes'
import { SampleDayNotice } from './SampleDayNotice'

const MANAGER: Step[] = [
  { title: 'Check the cars at risk', text: 'The At risk list shows which cars may miss their pickup time, why, and a suggested fix.' },
  { title: 'Optimise the plan', text: 'Optimise today\'s plan previews a better schedule. Nothing changes until you press Apply.' },
  { title: 'Report problems as they happen', text: 'Late parts, walk-ins, jobs running over. The forecast updates straight away.' },
  { title: 'Play the day forward', text: 'Workshop time is simulated. Use +15 min or +1 hr next to Workshop time, at the top of the page, to watch the day unfold.' },
]
const VIEWER: Step[] = [
  { title: 'Check the cars at risk', text: 'The At risk list shows which cars may miss their pickup time and why.' },
  { title: 'Open any car', text: 'Click a car in the lanes or on the Cars page to see its timing and the reasons behind it.' },
  { title: 'Ask what-if questions', text: 'Open the Assistant and try "What if Arjun leaves at 2 PM?". What-ifs never change the plan.' },
  { title: 'Changes come from managers', text: 'Your role can look at everything; a service manager approves any change to the plan.' },
]

export function TodayPage() {
  const { can } = useAuth()
  return (
    <>
      <SampleDayNotice />
      <GettingStarted id={can('plan') ? 'manager' : 'viewer'} steps={can('plan') ? MANAGER : VIEWER} />
      <Cluster />
      <div className="today-grid">
        <div className="stack">
          <Lanes />
        </div>
        <div className="stack">
          <Attention />
          <ActivityFeed />
        </div>
      </div>
    </>
  )
}
