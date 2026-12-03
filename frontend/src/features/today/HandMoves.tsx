import { api } from '../../api/client'
import { Icon } from '../../components/ui/Icon'
import { useAuth } from '../../state/AuthContext'
import { useLoadedLane } from '../../state/LaneContext'

/** "Kia Sonet, Hyundai i20 and 2 more" */
function carList(cars: string[]) {
  if (cars.length <= 3) return cars.length === 1 ? cars[0] : `${cars.slice(0, -1).join(', ')} and ${cars[cars.length - 1]}`
  return `${cars.slice(0, 2).join(', ')} and ${cars.length - 2} more`
}

/** Cars a manager moved by hand since Foresight last planned the day, and the way back to that plan. */
export function useHandMoves() {
  const { state, run, busy } = useLoadedLane()
  const { can } = useAuth()
  const moved = can('plan') ? state.hand_moves ?? [] : []
  const undo = () => run('Putting your moves back', api.undoMoves, "Back on Foresight's plan")
  return { moved, undo, busy }
}

/** A strip under the dials while any car sits where the manager put it rather than where Foresight planned it. */
export function HandMoves({ boxed = false }: { boxed?: boolean }) {
  const { moved, undo, busy } = useHandMoves()
  if (!moved.length) return null
  const cars = moved.map(m => m.car)
  return (
    <div className={`handmoves${boxed ? ' handmoves-boxed' : ''}`} role="status">
      <Icon name="move" size={16} />
      <p>
        <b>{moved.length === 1 ? `You moved the ${cars[0]} by hand.` : `You moved ${moved.length} cars by hand: ${carList(cars)}.`}</b>
        <span>Foresight's plan from before your moves is kept, so you can go back to it.</span>
      </p>
      <button className="btn" disabled={!!busy} onClick={undo}><Icon name="undo" size={16} />Undo my moves</button>
    </div>
  )
}
