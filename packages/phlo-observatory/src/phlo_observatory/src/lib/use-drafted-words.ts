/** Drafts of descriptions to go over, which stay until each one is saved or discarded. */
import * as React from 'react'
import { useSuggestions } from './use-suggestions'
import { useWording } from './use-wording'
import type { Ask, NewAsk, Suggestions } from './data/api/assistant'
import type { Env } from './data/types'
import type { Draft } from './use-wording'

export type Drafting = ReturnType<typeof useDraftedWords>

export function useDraftedWords({
  env,
  kind,
  asset,
  ready,
  read,
  open,
}: {
  env: Env
  kind: 'descriptions' | 'semantic_descriptions'
  asset?: string
  ready: boolean
  /** The drafts in an answer, by key. It has to stay the same function. */
  read: (result: Ask['result']) => Record<string, Draft>
  /** Whether this still has no description. An older draft is only for those. */
  open: (key: string) => boolean
}) {
  const suggesting = useSuggestions(env, kind, ready, asset)
  const { asking, rounds, settle } = suggesting
  const here = asking.asked?.id
  const leftIn = ({ id, result, settled }: Suggestions) =>
    Object.fromEntries(
      Object.entries(read(result)).filter(
        ([key]) =>
          !settled.some(({ item }) => item === key) &&
          (id === here || open(key)),
      ),
    )
  // The answer that was asked for here, or else the newest with something left in it.
  const round =
    rounds.find(({ id }) => id === here) ??
    rounds.find((one) => Object.keys(leftIn(one)).length > 0)
  const wording = useWording((keys) => {
    if (round) void settle(round.id, keys)
  })
  const { offer } = wording
  const drafts = round ? JSON.stringify(leftIn(round)) : '{}'
  React.useEffect(() => {
    offer(JSON.parse(drafts) as Record<string, Draft>)
  }, [drafts, offer])
  return {
    asking,
    wording,
    /** The answer that the drafts come from. */
    round: round ?? null,
    ask: (ask: NewAsk) => void suggesting.ask(ask),
    stop: () => void suggesting.stop(),
    /** These were saved, with this change. */
    saved: async (keys: Array<string>, change: string) => {
      if (!round) return
      const drafted = read(round.result)
      await settle(
        round.id,
        keys.filter((key) => key in drafted),
        change,
      )
    },
  }
}
