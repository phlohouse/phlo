/** Which change a model goes in: one of its own, or one that is open already. */
import { getChanges, mostModels } from '@/lib/data/api/changes'
import { changeTitle } from '@/lib/changes'
import { isOpen } from '@/lib/models'
import { remember, useRemembered } from '@/lib/remembered'
import { useRead } from '@/lib/use-read'
import { Select } from '@/components/ui/select'
import type { ChangeSummary } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

const key = (env: Env) => `phlo:into-change:${env}`

/** The next model that someone writes goes in this change, until they pick another. */
export const setInto = (env: Env, id: string | null) => remember(key(env), id)

/** Whether a model can still join it. */
const takesMore = (change: ChangeSummary) =>
  change.mine &&
  change.builds &&
  isOpen(change) &&
  change.models.length < mostModels

/** The open changes of whoever looks, and the one that was picked, if it is still open. */
export function useInto(env: Env, wanted = true) {
  const changes = useRead(
    ['changes', env],
    () => getChanges({ data: { env } }),
    wanted,
  ).value
  const stored = useRemembered(key(env), (value) =>
    typeof value === 'string' ? value : null,
  )
  const open = (changes?.items ?? []).filter(takesMore)
  const picked = open.find(({ id }) => id === stored)
  return {
    open,
    into: picked?.id,
    pick: (id: string | null) => setInto(env, id),
  }
}
export type Into = ReturnType<typeof useInto>

/** Nothing to choose while no change is open. */
export function WhichChange({
  into: { open, into, pick },
  className,
}: {
  into: Into
  className?: string
}) {
  return open.length ? (
    <Select
      aria-label="Which change it goes in"
      className={className}
      value={into ?? ''}
      onValueChange={(id) => pick(id || null)}
      options={[
        { value: '', label: 'In a change of its own' },
        ...open.map((change) => ({
          value: change.id,
          label: `In “${changeTitle(change)}”`,
        })),
      ]}
    />
  ) : null
}
