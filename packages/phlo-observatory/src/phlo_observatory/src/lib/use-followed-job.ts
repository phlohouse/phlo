/** Follows something the lakehouse's computer does, whoever asked for it. */
import * as React from 'react'
import { getHostJob, isOver } from '@/lib/data/api/host'
import type { HostJobWithLines } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

const pause = 1000

/** The job as it is now. `onOver` hears of the end, and whether it was seen at work before. */
export function useFollowedJob(
  env: Env,
  id: string | null,
  onOver?: (seenAtWork: boolean) => void,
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
        const now = await getHostJob({ data: { env, id } })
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
  }, [env, id])
  return { job: seen?.id === id ? seen : null, away }
}
