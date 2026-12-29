/** Keeps a page fresh while the runs that were started from it are going. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { getRunPage } from '@/lib/data/api/activity'
import { lookAtWork } from './use-work'
import type { Env } from '@/lib/data/types'

const EVERY = 3000
/** A run that no one knows after this many looks is not one to wait for. */
const LOOKS = 20

/** Give it the runs that were just started; the page is read again until the last is over. */
export function useStartedRuns(env: Env) {
  const router = useRouter()
  const [runs, setRuns] = React.useState<Array<string> | null>(null)
  React.useEffect(() => {
    if (!runs) return
    lookAtWork()
    const last = runs.at(-1)
    let wanted = true
    let timer: number | undefined
    let unknown = 0
    const look = async () => {
      const state = last
        ? await getRunPage({ data: { env, id: last } }).then(
            ({ story }) => story.run.state,
            () => null,
          )
        : null
      if (!wanted) return
      unknown = state === null ? unknown + 1 : 0
      const going =
        state === null
          ? unknown < LOOKS
          : state === 'running' || state === 'waiting'
      void router.invalidate()
      if (going) timer = window.setTimeout(() => void look(), EVERY)
      else setRuns(null)
    }
    timer = window.setTimeout(() => void look(), EVERY)
    return () => {
      wanted = false
      window.clearTimeout(timer)
    }
  }, [router, env, runs])
  return setRuns
}
