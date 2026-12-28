/**
 * What the model suggested, several things at a time. phlo keeps them until someone has decided
 * about each, so making one, leaving the page or loading it again loses none of the others.
 */
import * as React from 'react'
import { getSuggestions, settleSuggestions } from './data/api/assistant'
import { useAsk } from './use-ask'
import { readAgain, useRead } from './use-read'
import type {
  Ask,
  NewAsk,
  Settled,
  SuggestionKind,
  Suggestions,
} from './data/api/assistant'
import type { Env } from './data/types'

const none: Array<Suggestions> = []

export type Suggesting = ReturnType<typeof useSuggestions>

export function useSuggestions(
  env: Env,
  kind: SuggestionKind,
  ready: boolean,
  /** Only what was suggested for this table. */
  asset?: string,
) {
  const asking = useAsk(env, { goesOn: true })
  const { value } = useRead(
    ['suggestions', env, kind, asset ?? null],
    () => getSuggestions({ data: { env, kind, asset_id: asset } }),
    ready,
  )
  const kept = value?.items ?? none
  // What was decided here shows at once, before phlo has written it down.
  const [mine, setMine] = React.useState<
    Partial<Record<string, Array<Settled>>>
  >({})
  const [table, setTable] = React.useState<string>()
  const stopped = React.useRef(new Set<string>())
  const { asked, busy, run } = asking

  const newest = kept.at(0)
  React.useEffect(() => {
    // Someone left while it was answered, and is back before it is done.
    if (
      newest?.state === 'working' &&
      !asked &&
      !busy &&
      !stopped.current.has(newest.id)
    )
      void run(() => Promise.resolve(newest))
  }, [newest, asked, busy, run])

  const over = asked && asked.state !== 'working' ? asked.id : null
  React.useEffect(() => {
    if (over) void readAgain('suggestions', env, kind)
  }, [over, env, kind])

  const rounds = React.useMemo(() => {
    const withMine = (ask: Ask, was?: Suggestions): Suggestions => {
      const now = mine[ask.id] ?? []
      const settled = (was?.settled ?? []).filter(
        ({ item }) => !now.some((one) => one.item === item),
      )
      return {
        ...ask,
        asset_id: was?.asset_id ?? table ?? null,
        settled: [...settled, ...now],
      }
    }
    return [
      ...(asked
        ? [
            withMine(
              asked,
              kept.find(({ id }) => id === asked.id),
            ),
          ]
        : []),
      ...kept
        .filter(({ id }) => id !== asked?.id)
        .map((round) => withMine(round, round)),
    ]
  }, [asked, kept, mine, table])

  return {
    asking,
    /** Each answer, the newest first. */
    rounds,
    ask: (ask: NewAsk) => {
      setTable(ask.asset_id)
      return asking.ask(ask)
    },
    /** What was ready by then stays. */
    stop: async () => {
      if (asked) stopped.current.add(asked.id)
      await asking.stop()
      await readAgain('suggestions', env, kind)
    },
    /** They became this change, or with null nobody wants them. */
    settle: async (
      id: string,
      items: Array<string>,
      change: string | null = null,
    ) => {
      if (!items.length) return
      const now = items.map((item) => ({ item, change, live: false }))
      setMine((all) => ({
        ...all,
        [id]: [
          ...(all[id] ?? []).filter(({ item }) => !items.includes(item)),
          ...now,
        ],
      }))
      // When this fails they are offered again later, which is better than losing them.
      await settleSuggestions({ data: { env, id, items, change } }).catch(
        () => undefined,
      )
      await readAgain('suggestions', env, kind)
      setMine((all) => ({
        ...all,
        [id]: all[id]?.filter((one) => !now.includes(one)),
      }))
    },
  }
}
