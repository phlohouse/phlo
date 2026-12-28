/** What runs are called and how they are doing, and reading more of them as someone asks. */
import * as React from 'react'
import { getActivityRuns } from '@/lib/data/api/activity'
import { formatJobLabel } from '@/lib/utils'
import { useJobName } from '@/components/pipelines/job-name'
import { errorWords, listed, tableName } from '@/lib/words'
import { Badge } from '@/components/ui/badge'
import type { MarkTone } from '@/components/ui/marks'
import type { ActivityRun, RunState } from '@/lib/data/api/activity'
import type { NameOfJob } from '@/components/pipelines/job-name'

export const stateLabel: Record<RunState, string> = {
  worked: 'Worked',
  failed: 'Failed',
  running: 'Running',
  waiting: 'Waiting',
  cancelled: 'Cancelled',
}
const stateBadge: Record<RunState, 'ok' | 'bad' | 'info' | 'neutral'> = {
  worked: 'ok',
  failed: 'bad',
  running: 'info',
  waiting: 'neutral',
  cancelled: 'neutral',
}
export const stateMark: Record<RunState, MarkTone> = {
  worked: 'ok',
  failed: 'bad',
  running: 'now',
  waiting: 'none',
  cancelled: 'none',
}

export function StateBadge({ state }: { state: RunState }) {
  return <Badge variant={stateBadge[state]}>{stateLabel[state]}</Badge>
}

/** The runs of a load of many days are one entry, whichever of them it is on. */
export const entryId = ({ run_id, backfill }: ActivityRun) =>
  backfill?.id ?? run_id

/** What a run was for: its tables when it has some, and its job otherwise. */
export function runName(
  run: {
    tables: Array<string>
    table_count: number
    job_id: string
  },
  nameOf: NameOfJob = formatJobLabel,
) {
  return run.tables.length
    ? listed(run.tables.map(tableName), run.table_count)
    : nameOf(run.job_id)
}

export const RunName = ({ run }: { run: Parameters<typeof runName>[0] }) => (
  <>{runName(run, useJobName())}</>
)

type RunsQuery = Parameters<typeof getActivityRuns>[0]['data']
type FirstRuns = { items: Array<ActivityRun>; next_cursor: string | null }

/** The first page of runs, and the ones after it that someone asked for. */
export function useMoreRuns(first: FirstRuns, query: RunsQuery) {
  const question = JSON.stringify(query)
  const [read, setRead] = React.useState<{
    question: string
    items: Array<ActivityRun>
    next: string | null
  } | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string>()
  // Runs that were read for other filters are not part of this list.
  const more = read?.question === question ? read : null
  const next = more ? more.next : first.next_cursor
  // The first page is read again every so often, so runs can be in both.
  const seen = new Set(first.items.map(entryId))
  const items = [
    ...first.items,
    ...(more?.items ?? []).filter((run) => !seen.has(entryId(run))),
  ]
  async function ask() {
    if (!next || busy) return
    setBusy(true)
    setError(undefined)
    try {
      const page = await getActivityRuns({ data: { ...query, cursor: next } })
      setRead((before) => ({
        question,
        items: [
          ...(before?.question === question ? before.items : []),
          ...page.items,
        ],
        next: page.next_cursor,
      }))
    } catch (caught) {
      setError(errorWords(caught))
    } finally {
      setBusy(false)
    }
  }
  return { items, busy, error, more: next ? () => void ask() : null }
}
