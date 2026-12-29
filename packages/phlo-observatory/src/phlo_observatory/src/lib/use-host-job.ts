/** Asks the lakehouse's computer for something and follows it to the end. */
import * as React from 'react'
import { askHost, getHostJob, isOver } from '@/lib/data/api/host'
import { lookAtWork, wasShown } from './use-work'
import { errorWords } from './words'
import type { HostJob, HostJobWithLines } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

const pause = 1000

export type HostAsk = {
  kind: string
  details: Parameters<typeof askHost>[0]['data']['details']
}

export function useHostJob(env: Env, onOver?: (job: HostJob) => void) {
  const [job, setJob] = React.useState<HostJobWithLines | null>(null)
  const [asking, setAsking] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  // The change can take these pages or the API away for a while.
  const [away, setAway] = React.useState(false)
  const over = React.useRef(onOver)
  over.current = onOver
  const id = job && !isOver(job) ? job.id : null

  React.useEffect(() => {
    if (!id) return
    let gone = false
    let timer: number
    const look = async () => {
      try {
        const now = await getHostJob({ data: { env, id } })
        if (gone) return
        setAway(false)
        setJob(now)
        if (isOver(now)) {
          wasShown(env, id)
          over.current?.(now)
          return
        }
      } catch {
        if (gone) return
        setAway(true)
      }
      timer = window.setTimeout(() => void look(), pause)
    }
    timer = window.setTimeout(() => void look(), pause)
    return () => {
      gone = true
      window.clearTimeout(timer)
      // Where nobody follows it any more, the bar does.
      lookAtWork()
    }
  }, [env, id])

  const ask = async (what: HostAsk) => {
    setError(null)
    setJob(null)
    setAsking(true)
    try {
      setJob({ ...(await askHost({ data: { env, ...what } })), lines: [] })
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setAsking(false)
    }
  }
  /** Goes on with something that was asked for before, here or by someone else. */
  const follow = (known: HostJob) => {
    setError(null)
    setJob({ ...known, lines: [] })
  }
  const startOver = () => {
    setJob(null)
    setError(null)
  }
  return {
    startOver,
    job,
    busy: asking || id !== null,
    away,
    error,
    ask,
    follow,
  }
}
