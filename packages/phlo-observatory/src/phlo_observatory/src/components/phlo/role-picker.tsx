/** Chooses the role to work in, for all of Observatory or for one notebook. */
import { useRouter } from '@tanstack/react-router'
import { CheckIcon, ChevronDownIcon } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { keepRole } from '@/lib/data/api/role'
import { cn } from '@/lib/utils'
import type * as React from 'react'

export type RoleOption = { value: string; label: string; says?: string }

export const EVERY_ROLE = 'every-role:'
const named = (role: string): RoleOption => ({
  value: `role:${role}`,
  label: role,
})
export const roleValue = (role: string | null) =>
  role === null ? EVERY_ROLE : `role:${role}`
const roleOf = (value: string) =>
  value === EVERY_ROLE ? null : value.slice('role:'.length)

export function RolePicker({
  label,
  options,
  value,
  onPick,
  className,
  children,
}: {
  label: string
  options: ReadonlyArray<RoleOption>
  value: string
  onPick: (value: string) => void
  className?: string
  children: React.ReactNode
}) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={label}
        title={label}
        className={cn(
          'flex min-w-0 cursor-pointer items-center gap-1 rounded-sm outline-none hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring',
          className,
        )}
      >
        {children}
        <ChevronDownIcon className="size-3 shrink-0" aria-hidden />
      </DropdownMenuTrigger>
      <DropdownMenuContent className="max-h-[60dvh] w-60 overflow-y-auto">
        <DropdownMenuLabel>Work in one role</DropdownMenuLabel>
        {options.map((option) => {
          const on = option.value === value
          return (
            <DropdownMenuItem
              key={option.value}
              aria-current={on ? 'true' : undefined}
              className={cn(on && 'bg-soft')}
              onClick={() => onPick(option.value)}
            >
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="truncate">{option.label}</span>
                {option.says ? (
                  <span className="truncate text-xs text-muted-foreground">
                    {option.says}
                  </span>
                ) : null}
              </span>
              {on ? (
                <CheckIcon
                  className="size-3.5 shrink-0 text-link"
                  aria-hidden
                />
              ) : null}
            </DropdownMenuItem>
          )
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export type RolesOfSomeone = {
  roles: ReadonlyArray<string>
  /** The one role in use, or null when all of them count. */
  role: string | null
  /** What they may choose from. */
  usable_roles: ReadonlyArray<string>
}

/** Every page follows the role that is picked here. */
export function ObservatoryRole({
  identity,
  className,
}: {
  identity: RolesOfSomeone
  className?: string
}) {
  const router = useRouter()
  const { role, roles, usable_roles: usable } = identity
  const says = role ?? (roles.join(', ') || 'No assigned roles')
  if (usable.length < 2 && role === null)
    return <div className={cn('truncate', className)}>{says}</div>
  return (
    <RolePicker
      label={role ? `Working as ${role}. Change role` : 'Change role'}
      options={[
        { value: EVERY_ROLE, label: 'All my roles' },
        ...usable.map(named),
      ]}
      value={roleValue(role)}
      onPick={(next) => {
        keepRole(roleOf(next))
        void router.invalidate()
      }}
      className={className}
    >
      <span className="truncate">{role ? `As ${role}` : says}</span>
    </RolePicker>
  )
}

/** The role of a notebook's SQL, which can differ from the rest of Observatory. */
export function NotebookRolePicker({
  identity,
  role,
  onPick,
  className,
}: {
  identity: RolesOfSomeone
  role: string | null | undefined
  onPick: (role: string | undefined) => void
  className?: string
}) {
  const { usable_roles: usable } = identity
  if (usable.length < 2 && role === undefined) return null
  const others = role && !usable.includes(role) ? [role] : []
  const outside = identity.role ?? 'all your roles'
  return (
    <RolePicker
      label="Role of this notebook"
      options={[
        { value: '', label: 'Same as Observatory', says: outside },
        // USE ROLE ALL in a cell gets here. Only a role is saved with a notebook.
        ...(role === null
          ? [{ value: EVERY_ROLE, label: 'All my roles' }]
          : []),
        ...[...others, ...usable].map(named),
      ]}
      value={role === undefined ? '' : roleValue(role)}
      onPick={(next) => {
        // "All my roles" is only in the list while it is the one in use.
        if (next !== EVERY_ROLE) onPick(roleOf(next) || undefined)
      }}
      className={className}
    >
      <span className="truncate">
        As {role === undefined ? outside : (role ?? 'all your roles')}
      </span>
    </RolePicker>
  )
}
