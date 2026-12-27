/** Looks for a newer phlo when someone opens the Upgrades page, and says how that goes. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { isOver } from '@/lib/data/api/host'
import { isDue } from './upgrades'
import { useHostJob } from './use-host-job'
import type { HostJobWithLines, HostJobs } from '@/lib/data/api/host'
import type { UpgradesLook } from '@/lib/data/api/upgrades'
import type { Env } from '@/lib/data/types'

const kind = 'upgrades.plan'

export type UpdateCheck = {
  /** What the page showed before is not certain any more, and the new answer is on its way. */
  checking: boolean
  job: HostJobWithLines | null
  away: boolean
  /** Why the last one did not work. */
  problem: string | null
  again: () => void
}

/** What the lakehouse's computer is doing now, and whether what it saw is old. */
function standing(
  look: UpgradesLook,
  host: HostJobs | null,
  job: HostJobWithLines | null,
) {
  const jobs = host?.items ?? []
  const going = jobs.filter((one) => !isOver(one))
  const seen = look.seen_at === null ? 0 : Date.parse(look.seen_at)
  return {
    begun: going.find((one) => one.kind === kind && !one.left_alone),
    // Something finished after the computer looked. It looks again by itself.
    behind:
      look.helper.running &&
      [...jobs, ...(job ? [job] : [])].some(
        ({ finished_at: at }) => at !== null && Date.parse(at) > seen,
      ),
    free: look.helper.running && going.length === 0,
  }
}

/** Why the last check did not work. */
const problemOf = (job: HostJobWithLines | null) =>
  job && isOver(job) && job.state !== 'done'
    ? (job.said ?? 'It did not work.')
    : null

export function useUpdateCheck({
  env,
  look,
  host,
  now,
  paused,
}: {
  env: Env
  look: UpgradesLook | null
  host: HostJobs | null
  now: string
  /** Something else has the page's attention, such as the upgrade itself. */
  paused: boolean
}): UpdateCheck {
  const router = useRouter()
  const work = useHostJob(env, () => void router.invalidate())
  const { job, busy, away, error, ask, follow } = work
  // When someone came to the page. Null once that was answered with a check.
  const [came, setCame] = React.useState<string | null>(now)
  const { begun, behind, free } = look
    ? standing(look, host, job)
    : { begun: undefined, behind: false, free: false }
  // What the page shows is true, and nothing is in the way of a check.
  const settled = free && !behind && !busy && !paused ? look?.result : null
  const due = Boolean(came && settled && isDue(settled, came))
  const again = () => {
    setCame(null)
    void ask({ kind, details: {} })
  }

  React.useEffect(() => {
    if (busy) return
    // Someone else asked, or this page did before it was read again.
    if (begun) {
      setCame(null)
      follow(begun)
    } else if (due) again()
    else if (settled) setCame(null)
  })

  React.useEffect(() => {
    const returned = () => {
      if (!document.hidden) setCame(new Date().toISOString())
    }
    document.addEventListener('visibilitychange', returned)
    return () => document.removeEventListener('visibilitychange', returned)
  }, [])

  return {
    checking: busy || due || behind || begun !== undefined,
    job,
    away,
    problem: error ?? problemOf(job),
    again,
  }
}
