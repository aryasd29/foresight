import type { Me, Permission } from '../../types'
import type { IconName } from '../ui/Icon'

export interface NavItem { to: string; label: string; icon: IconName; need?: Permission; tech?: boolean; manage?: boolean }

/** Every page, in sidebar order. "Manage" pages sit in their own group. */
export const NAV: NavItem[] = [
  { to: '/my-day', label: 'My day', icon: 'calendar', tech: true },
  { to: '/', label: 'Today', icon: 'home', need: 'view_all' },
  { to: '/cars', label: 'Cars', icon: 'car', need: 'view_all' },
  { to: '/workshop', label: 'Workshop', icon: 'garage', need: 'view_all' },
  { to: '/insights', label: 'Insights', icon: 'chart', need: 'view_all' },
  { to: '/setup', label: 'Setup', icon: 'sliders', need: 'setup', manage: true },
  { to: '/dealership', label: 'Dealership', icon: 'shops', need: 'dealership', manage: true },
  { to: '/people', label: 'People', icon: 'users', need: 'users', manage: true },
]

/** Where this person starts. Technicians see only their own bay, so My day is their home. */
export const homeFor = (can: (p: Permission) => boolean) => can('view_all') ? { to: '/', label: 'Today' } : { to: '/my-day', label: 'My day' }

/** The pages this person can open. */
export const navFor = (me: Me, can: (p: Permission) => boolean) =>
  NAV.filter(l => (l.need ? can(l.need) : true) && (!l.tech || !!me.tech_id || !can('view_all')))
