/** Derives who sees which columns of a table from its access policy view. */
import type { TableAccess } from '@/lib/data/api/assets'

export type Policy = TableAccess['policies'][number]
type Surface = TableAccess['enforcers'][number]['surfaces'][number]

export type ColumnAccess = {
  name: string
  type: string | null
  /** What is shown instead, and to whom. */
  masks: Array<{
    mask: string | null
    label: string | null
    earlier: boolean
    to: string
  }>
  labels: TableAccess['labels']
  observed: boolean
}

/** Observed columns in order, each with its masks; masks naming no observed column come last. */
export function columnAccess(
  columns: ReadonlyArray<{ name: string; type: string | null }>,
  policies: ReadonlyArray<Policy>,
  labels: TableAccess['labels'] = [],
): Array<ColumnAccess> {
  const masks = policies.flatMap((policy) =>
    policy.column_masks.map((one) => ({ ...one, to: whom(policy) })),
  )
  const of = (name: string) =>
    masks
      .filter(({ column }) => column.toLowerCase() === name.toLowerCase())
      .map(({ mask, label, earlier, to }) => ({ mask, label, earlier, to }))
  const labelsOf = (name: string) =>
    labels.filter(({ column }) => column.toLowerCase() === name.toLowerCase())
  const seen = new Set(columns.map(({ name }) => name.toLowerCase()))
  const unknown = new Map(
    masks
      .filter(
        ({ column, earlier }) => !earlier && !seen.has(column.toLowerCase()),
      )
      .map(({ column }) => [column.toLowerCase(), column]),
  )
  return [
    ...columns.map(({ name, type }) => ({
      name,
      type: type === 'None' ? null : type,
      masks: of(name),
      labels: labelsOf(name),
      observed: true,
    })),
    ...[...unknown.values()].map((name) => ({
      name,
      type: null,
      masks: of(name),
      labels: labelsOf(name),
      observed: false,
    })),
  ]
}

const listed = (names: Array<string>) =>
  names.length < 2
    ? names.join('')
    : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`

/** "role sales and bi", or "everyone except role finance". */
export function whom(policy: Policy): string {
  const names = (
    roles: ReadonlyArray<string> | null,
    users: ReadonlyArray<string> | null,
  ) =>
    listed([...(roles ?? []).map((role) => `role ${role}`), ...(users ?? [])])
  return policy.roles || policy.users
    ? names(policy.roles, policy.users)
    : `everyone except ${names(policy.except_roles, policy.except_users)}`
}

/**
 * Whether the masks and row filter hold for a user, or for who works in a role.
 *
 * Names match exactly, as engines match them. An engine that knows only users
 * hides what is hidden from a role from everyone whom the rule does not spare.
 */
export function isRestricted(
  policy: Policy,
  name: string,
  surface: Pick<Surface, 'applies_to' | 'roles_hold'>,
): boolean {
  if (surface.applies_to === 'everyone') return true
  if (surface.applies_to === 'nobody') return false
  const named = (names: ReadonlyArray<string> | null) =>
    names?.includes(name) ?? false
  if (
    surface.applies_to === 'listed_users' &&
    (policy.roles || policy.except_roles)
  )
    return surface.roles_hold && !named(policy.except_users)
  if (policy.users || policy.roles)
    return named(policy.users) || named(policy.roles)
  return !named(policy.except_users) && !named(policy.except_roles)
}

/** One sentence naming who the policies restrict. */
export const restrictedReaders = (policies: ReadonlyArray<Policy>) =>
  `Some of it is hidden from ${[...new Set(policies.map(whom))].join(', and from ')}.`

/** Engines that people can also connect to themselves, where no rule holds as all name roles. */
export const enginesWithout = ({
  enforcers,
  policies,
}: Pick<TableAccess, 'enforcers' | 'policies'>) =>
  policies.every((policy) => policy.roles || policy.except_roles)
    ? enforcers
        .filter((enforcer) =>
          enforcer.surfaces.some(
            (surface) =>
              surface.applies_to === 'listed_users' && !surface.roles_hold,
          ),
        )
        .map((enforcer) => enforcer.engine)
    : []

/** What a restricted reader gets: masked columns, filtered rows, or both. */
export function restrictedLabel(policies: ReadonlyArray<Policy>): string {
  const masked = policies.some((policy) => policy.column_masks.length > 0)
  const filtered = policies.some((policy) => policy.row_filter !== null)
  if (masked && filtered) return 'Some columns and rows hidden'
  return filtered ? 'Some rows hidden' : 'Some columns hidden'
}
