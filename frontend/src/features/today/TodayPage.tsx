import { Icon } from '../../components/ui/Icon'
import { useLoadedLane } from '../../state/LaneContext'
import { ActivityFeed } from './ActivityFeed'
import { Attention } from './Attention'
import { Cluster } from './Cluster'
import { Lanes } from './Lanes'

export function TodayPage() {
  const { openCompare, busy } = useLoadedLane()
  return (
    <>
      <Cluster />
      <div className="today-grid">
        <div className="stack">
          <Lanes />
          <button className="proof" onClick={openCompare} disabled={!!busy}>
            <Icon name="compare" size={22} />
            <span><b>See the difference Foresight made</b><span>The same day, replayed with and without it</span></span>
            <Icon name="chevron" />
          </button>
        </div>
        <div className="stack">
          <Attention />
          <ActivityFeed />
        </div>
      </div>
    </>
  )
}
