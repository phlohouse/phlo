/** Reads a problem, and changes it. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import {
  changeProblem,
  getProblem,
  getProblemOfReason,
} from '@/lib/data/api/problems'
import { readAgain, useRead } from '@/lib/use-read'
import { errorWords } from '@/lib/words'
import type { ProblemChange } from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'

const key = 'problem'

export const useProblem = (env: Env, id: string) =>
  useRead([key, env, id], () => getProblem({ data: { env, id } }))

/** The latest time that loads failed for a reason. */
export const useProblemOfReason = (env: Env, reason: string) =>
  useRead([key, env, 'reason', reason], () =>
    getProblemOfReason({ data: { env, reason } }),
  )

export const problemKey = (...more: ReadonlyArray<unknown>) => [key, ...more]

/** Someone changed one, so every page that shows it reads it again. */
export const readProblemsAgain = () => readAgain(key)

/** The same key for the same request, so that sending it again after an error does it once. */
export function useRequestKeys() {
  const keys = React.useRef(new Map<string, string>())
  return {
    keyFor: (request: unknown) => {
      const words = JSON.stringify(request)
      const known = keys.current.get(words) ?? crypto.randomUUID()
      keys.current.set(words, known)
      return known
    },
    /** It arrived. The same request is a new one from now on. */
    arrived: () => keys.current.clear(),
  }
}

export function useProblemChange(env: Env, id: string) {
  const router = useRouter()
  const { keyFor, arrived } = useRequestKeys()
  const [busy, setBusy] = React.useState<ProblemChange['do']>()
  const [error, setError] = React.useState<string>()
  /** Does it and says whether that worked. */
  async function run(what: ProblemChange['do'], work: () => Promise<unknown>) {
    if (busy) return false
    setBusy(what)
    setError(undefined)
    try {
      await work()
      await Promise.all([readProblemsAgain(), router.invalidate()])
      return true
    } catch (caught) {
      setError(errorWords(caught))
      return false
    } finally {
      setBusy(undefined)
    }
  }
  return {
    busy,
    error,
    run,
    change: (change: ProblemChange) =>
      run(change.do, async () => {
        await changeProblem({ data: { env, id, key: keyFor(change), change } })
        arrived()
      }),
  }
}
export type Changing = ReturnType<typeof useProblemChange>
