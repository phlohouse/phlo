/** Whether anything answers these pages, so that they keep what they show while nothing does. */
import * as React from 'react'
import { getApiAnswers } from '@/lib/data/api/reach'
import { useReadAgain } from '@/lib/panes/context'

const lookAgainAfter = 3000

export type Away = {
  /** What does not answer: phlo's API, or Observatory's own server. */
  who: 'api' | 'observatory'
  since: number
}

let away: Away | null = null
const listeners = new Set<() => void>()
const listen = (listener: () => void) => {
  listeners.add(listener)
  return () => void listeners.delete(listener)
}

function note(who: Away['who'] | null) {
  if (who === (away?.who ?? null)) return
  away = who && { who, since: away?.since ?? Date.now() }
  for (const listener of listeners) listener()
}

/** Ask now. What is known about it changes on every page at once. */
export async function answers(): Promise<boolean> {
  let who: Away['who'] | null
  try {
    who = (await getApiAnswers()) ? null : 'api'
  } catch {
    who = 'observatory'
  }
  note(who)
  return who === null
}

/** What does not answer and since when, or null while everything does. */
export const useAway = () =>
  React.useSyncExternalStore(
    listen,
    () => away,
    () => null,
  )

/** Ask again until there is an answer, then read every open page again. */
export function useComesBack(gone: boolean) {
  const readAgain = useReadAgain()
  React.useEffect(() => {
    if (!gone) return
    let asking = false
    const ask = async () => {
      if (asking || document.hidden) return
      asking = true
      try {
        if (await answers()) await readAgain()
      } finally {
        asking = false
      }
    }
    void ask()
    const timer = window.setInterval(() => void ask(), lookAgainAfter)
    document.addEventListener('visibilitychange', ask)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', ask)
    }
  }, [readAgain, gone])
}
