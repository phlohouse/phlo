/** What can be done to a change. A new text is tried again straight away, where that is allowed. */
import { useActionPermission } from '@/components/phlo/action-availability'
import { useActs } from '@/components/changes/use-change'
import {
  deleteLeftOut,
  editChange,
  leaveOut,
  moveChange,
  reviewChange,
  runChange,
  takeBack,
} from '@/lib/data/api/changes'
import type { Change } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

export function useMoves(env: Env, change: Change) {
  const { act, busy, error } = useActs()
  const mayTry = useActionPermission('v1_change_try').allowed
  const data = { env, id: change.id }
  const ask = (what: 'try' | 'live' | 'undo', model?: string) =>
    runChange({ data: { ...data, what, model } })
  const alter = (...steps: Array<(now: Change) => Promise<Change>>) => {
    let now = change
    return act(
      ...steps.map((step) => async () => {
        now = await step(now)
      }),
      async () => {
        if (mayTry && now.builds) await ask('try')
      },
    )
  }
  return {
    act,
    busy,
    error,
    mayTry,
    tryIt: () => act(() => ask('try')),
    askForReview: () => act(() => moveChange({ data: { ...data, to: 'ask' } })),
    throwAway: () =>
      act(() => moveChange({ data: { ...data, to: 'throw-away' } })),
    sendBack: (said: string) =>
      act(() =>
        reviewChange({
          data: { ...data, digest: change.digest, approved: false, said },
        }),
      ),
    putLive: (approve: boolean) =>
      act(
        ...(approve
          ? [
              () =>
                reviewChange({
                  data: { ...data, digest: change.digest, approved: true },
                }),
            ]
          : []),
        () => ask('live'),
      ),
    undo: (model?: string) => act(() => ask('undo', model)),
    say: (note: string) =>
      act(() => editChange({ data: { ...data, digest: change.digest, note } })),
    write: (contents: Record<string, string>) =>
      alter(({ digest }) =>
        editChange({ data: { ...data, digest, contents } }),
      ),
    compareWithLive: () =>
      act(() =>
        editChange({
          data: { ...data, digest: change.digest, take_live: true },
        }),
      ),
    leaveOut: (models: Array<string>) =>
      alter(
        ...models.map(
          (model) =>
            ({ digest }: Change) =>
              leaveOut({ data: { ...data, digest, model } }),
        ),
      ),
    takeBack: (model: string) =>
      alter(() => takeBack({ data: { ...data, model } })),
    deleteLeftOut: (model: string) =>
      act(() => deleteLeftOut({ data: { ...data, model } })),
  }
}
export type Moves = ReturnType<typeof useMoves>
