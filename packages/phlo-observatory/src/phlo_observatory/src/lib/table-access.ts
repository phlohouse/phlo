/** Derives who sees which columns of a table from its access policy view. */
import type { TableAccess } from '@/lib/data/api/assets'

type Policy = NonNullable<TableAccess['policy']>
type AppliesTo =
  TableAccess['enforcers'][number]['surfaces'][number]['applies_to']

export type ColumnAccess = {
  name: string
  type: string | null
  mask: string | null
  observed: boolean
}

/** Observed columns in order, each with its mask; masks naming no observed column come last. */
export function columnAccess(
  columns: ReadonlyArray<{ name: string; type: string | null }>,
  policy: Policy | null,
): Array<ColumnAccess> {
  const masks = new Map(
    (policy?.column_masks ?? []).map((item) => [
      item.column.toLowerCase(),
      item,
    ]),
  )
  const rows: Array<ColumnAccess> = columns.map((column) => ({
    name: column.name,
    type: column.type === 'None' ? null : column.type,
    mask: masks.get(column.name.toLowerCase())?.mask ?? null,
    observed: true,
  }))
  const seen = new Set(columns.map((column) => column.name.toLowerCase()))
  for (const item of policy?.column_masks ?? [])
    if (!seen.has(item.column.toLowerCase()))
      rows.push({
        name: item.column,
        type: null,
        mask: item.mask,
        observed: false,
      })
  return rows
}

/** Whether ``user`` gets the masks and row filter on a surface; names match exactly, as engines match them. */
export function isRestricted(
  policy: Policy,
  user: string,
  appliesTo: AppliesTo,
): boolean {
  if (appliesTo === 'everyone') return true
  if (appliesTo === 'nobody') return false
  if (policy.users) return policy.users.includes(user)
  return !(policy.except_users ?? []).includes(user)
}

/** One sentence naming who the policy restricts where engines know the user. */
export function restrictedReaders(policy: Policy): string {
  if (policy.users) {
    const names = policy.users.join(', ')
    return policy.users.length === 1
      ? `Only ${names} is restricted.`
      : `Only ${names} are restricted.`
  }
  return `Everyone except ${(policy.except_users ?? []).join(', ')} is restricted.`
}

export const appliesToLabel: Record<AppliesTo, string> = {
  listed_users: 'Listed users',
  everyone: 'Everyone',
  nobody: 'Nobody (raw)',
}

/** What a restricted reader gets: masked columns, filtered rows, or both. */
export function restrictedLabel(policy: Policy): string {
  const masked = policy.column_masks.length > 0
  const filtered = policy.row_filter !== null
  if (masked && filtered) return 'Masked and filtered'
  return filtered ? 'Filtered' : 'Masked'
}
