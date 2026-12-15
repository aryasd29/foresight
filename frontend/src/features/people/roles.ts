import type { Role } from '../../types'

export const ROLES: { id: Role; label: string; can: string }[] = [
  { id: 'manager', label: 'Service manager', can: 'Plans the day and moves cars between technicians' },
  { id: 'technician', label: 'Technician', can: 'Sees only their own bay, and reports problems' },
  { id: 'viewer', label: 'View only', can: 'Looks at everything, changes nothing' },
  { id: 'admin', label: 'Admin', can: 'Runs every workshop, and decides who works in each' },
]
export const roleLabel = (id: Role) => ROLES.find(r => r.id === id)!.label
