/** What goes on in the lakehouse, and starting something that the bar then follows. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { askHost } from '@/lib/data/api/host'
import { getWork } from '@/lib/data/api/work'
import { readAgain, useRead } from './use-read'
import { errorWords } from './words'
import { jobPath, opensItsPage } from './work'
import type { HostJob } from '@/lib/data/api/host'
import type { Work } from '@/lib/data/api/work'
import type { Env } from '@/lib/data/types'
import type { HostAsk } from './use-host-job'
import type { Seen } from './work'

/** Someone waits for it while it goes on. Otherwise this only finds what others start. */
const often = 2_000
const seldom = 10_000

/** Look now, on every page that shows it. */
export const lookAtWork = () => void readAgain('work')

/** All that goes on or ended lately. Every part of the pages that asks shares one answer. */
export const useWork = (env: Env): Work | null =>
  useRead(['work', env], () => getWork({ data: { env } }), true, {
    withPage: false,
  }).value

/** The same, read again by itself, and whether the last answer did not come. */
export function useFollowedWork(env: Env) {
  const [going, setGoing] = React.useState(false)
  const [away, setAway] = React.useState(false)
  const { value } = useRead(
    ['work', env],
    async () => {
      try {
        const work = await getWork({ data: { env } })
        setAway(false)
        return work
      } catch (error) {
        setAway(true)
        throw error
      }
    },
    true,
    { every: going ? often : seldom, withPage: false },
  )
  const busy = value?.items.some(({ over }) => !over) ?? false
  React.useEffect(() => setGoing(busy), [busy])
  return { work: value, away }
}

const keyOf = (env: Env) => `phlo:work-seen:${env}`
const known = new Map<Env, Seen>()
const listeners = new Set<() => void>()
const listen = (listener: () => void) => {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

function seenIn(env: Env): Seen | null {
  const here = known.get(env)
  if (here) return here
  try {
    const kept = JSON.parse(
      localStorage.getItem(keyOf(env)) ?? 'null',
    ) as Seen | null
    if (kept && typeof kept.since === 'string' && Array.isArray(kept.ids)) {
      known.set(env, kept)
      return kept
    }
  } catch {
    // Nothing that can be read was kept, so it starts anew.
  }
  return null
}

function keep(env: Env, seen: Seen) {
  known.set(env, seen)
  try {
    localStorage.setItem(keyOf(env), JSON.stringify(seen))
  } catch {
    // This browser keeps nothing. The page still knows until it is closed.
  }
  for (const listener of listeners) listener()
}

/** Everything that is over by now was looked at. */
export const closeResults = (env: Env, now: string) =>
  keep(env, { since: now, ids: [] })

/** A window showed how this ended, so the bar does not say it once more. */
export function wasShown(env: Env, id: string) {
  const seen = seenIn(env)
  if (seen && !seen.ids.includes(id))
    keep(env, { ...seen, ids: [...seen.ids.slice(-50), id] })
}

/** What this browser has shown already. What ended before its first visit is not news. */
export function useSeen(env: Env, now: string | undefined): Seen | null {
  const seen = React.useSyncExternalStore(
    listen,
    () => seenIn(env),
    () => null,
  )
  React.useEffect(() => {
    if (!seen && now) keep(env, { since: now, ids: [] })
  }, [env, seen, now])
  return seen
}

/** Asks the lakehouse's computer for something. The bar follows it, or its page does. */
export function useStart(env: Env) {
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const start = async (what: HostAsk): Promise<HostJob | null> => {
    setBusy(true)
    setError(null)
    try {
      const job = await askHost({ data: { env, ...what } })
      lookAtWork()
      if (opensItsPage(job.kind))
        void navigate({ to: jobPath(job), search: { env } })
      return job
    } catch (reason) {
      setError(errorWords(reason))
      return null
    } finally {
      setBusy(false)
    }
  }
  return { start, busy, error }
}
