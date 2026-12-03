import type { Me, Permission } from '../../types'
import type { IconName } from '../ui/Icon'

export interface NavItem { to: string; label: string; icon: IconName; need?: Permission; tech?: boolean; manage?: boolean }

/** Every page, in sidebar order. "Manage" pages sit in their own group. */
export const NAV: NavItem[] = [
  { to: '/my-day', label: 'My day', icon: 'calendar', tech: true },
  { to: '/', label: 'Today', icon: 'home' },
  { to: '/cars', label: 'Cars', icon: 'car' },
  { to: '/workshop', label: 'Workshop', icon: 'garage' },
  { to: '/insights', label: 'Insights', icon: 'chart' },
  { to: '/setup', label: 'Setup', icon: 'sliders', need: 'setup', manage: true },
  { to: '/people', label: 'People', icon: 'users', need: 'users', manage: true },
]

/** The pages this person can open. */
export const navFor = (me: Me, can: (p: Permission) => boolean) =>
  NAV.filter(l => (l.need ? can(l.need) : true) && (!l.tech || !!me.tech_id))
