/** Follows something the lakehouse's computer does, whoever asked for it. */
import * as React from 'react'
import { getChange } from '@/lib/data/api/changes'
import { getHostJob, isOver } from '@/lib/data/api/host'
import type { HostJobWithLines } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

const pause = 1000

/** A job of a change, for whoever may see the change. Only admins see the list of all jobs. */
async function jobOfChange(
  env: Env,
  change: string,
  id: string,
): Promise<HostJobWithLines> {
  const { job, state } = await getChange({ data: { env, id: change } })
  if (job?.id === id) return job
  // A newer job took its place there, such as the one that undid the change.
  if (job && (state === 'live' || state === 'undone'))
    return { ...job, id, state: 'done', said: null, lines: [] }
  return getHostJob({ data: { env, id } })
}

/**
 * The job as it is now. `onOver` hears of the end, and whether it was seen at work before.
 * With the `change` that it is for, whoever may write changes can follow it too.
 */
export function useFollowedJob(
  env: Env,
  id: string | null,
  onOver?: (seenAtWork: boolean) => void,
  change: string | null = null,
) {
  const [seen, setSeen] = React.useState<HostJobWithLines | null>(null)
  const [away, setAway] = React.useState(false)
  const over = React.useRef(onOver)
  over.current = onOver
  React.useEffect(() => {
    if (!id) return
    let gone = false
    let atWork = false
    let timer: number
    const look = async () => {
      try {
        const now = change
          ? await jobOfChange(env, change, id)
          : await getHostJob({ data: { env, id } })
        if (gone) return
        setAway(false)
        setSeen(now)
        if (isOver(now)) {
          over.current?.(atWork)
          return
        }
        atWork = true
      } catch {
        if (gone) return
        setAway(true)
      }
      timer = window.setTimeout(() => void look(), pause)
    }
    void look()
    return () => {
      gone = true
      window.clearTimeout(timer)
    }
  }, [env, id, change])
  return { job: seen?.id === id ? seen : null, away }
}
