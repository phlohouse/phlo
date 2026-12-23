/** Lists runs, newest first, and reads more as someone asks for them. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getActivityRuns } from '@/lib/data/api/activity'
import { clock, day, span } from '@/lib/time'
import { cn } from '@/lib/utils'
import { counted, listed, number, tableName, teamName } from '@/lib/words'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { ActivityRun, RunState } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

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

export function StateBadge({ state }: { state: RunState }) {
  return <Badge variant={stateBadge[state]}>{stateLabel[state]}</Badge>
}

/** What a run was for: its tables when it has some, and its job otherwise. */
export function runName(run: {
  tables: Array<string>
  table_count: number
  job_id: string
}) {
  return run.tables.length
    ? listed(run.tables.map(tableName), run.table_count)
    : run.job_id
}

const columns =
  'lg:grid lg:grid-cols-[92px_minmax(0,1.3fr)_minmax(0,1fr)_120px_90px] lg:items-center lg:gap-4'

function RunRow({
  run,
  env,
  zone,
}: {
  run: ActivityRun
  env: Env
  zone: string
}) {
  return (
    <li>
      <Link
        to="/runs/$runId"
        params={{ runId: run.run_id }}
        search={{ env }}
        className={cn(
          'flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line-soft px-4 py-2.5 text-[13px] text-foreground hover:bg-soft lg:h-11 lg:py-0',
          columns,
        )}
      >
        <StateBadge state={run.state} />
        <span
          className="min-w-0 truncate font-medium"
          title={run.tables.join(', ')}
        >
          {runName(run)}
          {run.partition ? (
            <span className="font-normal text-muted-foreground">
              {' '}
              for {run.partition}
            </span>
          ) : null}
        </span>
        <span
          className={cn(
            'w-full min-w-0 truncate lg:w-auto',
            run.reason ? 'text-bad-text' : 'text-muted-foreground',
          )}
          title={run.reason ?? undefined}
        >
          {run.reason ?? run.teams.map(teamName).join(', ')}
        </span>
        <span className="text-muted-foreground tabular-nums">
          {day(run.created_at, zone)}, {clock(run.created_at, zone)}
        </span>
        <span className="text-right text-muted-foreground tabular-nums">
          {run.duration_seconds === null ? '' : span(run.duration_seconds)}
        </span>
      </Link>
    </li>
  )
}

export type RunsQuery = Parameters<typeof getActivityRuns>[0]['data']

export function RunList({
  first,
  query,
  zone,
}: {
  first: {
    total: number
    items: Array<ActivityRun>
    next_cursor: string | null
  }
  query: RunsQuery
  zone: string
}) {
  const [more, setMore] = React.useState<{
    items: Array<ActivityRun>
    next: string | null
  } | null>(null)
  const [state, setState] = React.useState<{ busy: boolean; error?: string }>({
    busy: false,
  })
  const next = more ? more.next : first.next_cursor
  // The first page is read again every so often, so runs can be in both.
  const seen = new Set(first.items.map((run) => run.run_id))
  const items = [
    ...first.items,
    ...(more?.items ?? []).filter((run) => !seen.has(run.run_id)),
  ]
  async function read() {
    if (!next || state.busy) return
    setState({ busy: true })
    try {
      const page = await getActivityRuns({ data: { ...query, cursor: next } })
      setMore((before) => ({
        items: [...(before?.items ?? []), ...page.items],
        next: page.next_cursor,
      }))
      setState({ busy: false })
    } catch (error) {
      setState({
        busy: false,
        error: error instanceof Error ? error.message : 'Could not read more.',
      })
    }
  }
  if (!items.length)
    return (
      <p className="m-0 border-t border-line px-4 py-6 text-center text-[13px] text-muted-foreground">
        No runs match.
      </p>
    )
  return (
    <>
      <div
        aria-hidden
        className={cn(
          'hidden h-8 border-t border-line px-4 text-xs text-muted-foreground',
          columns,
        )}
      >
        <span>Result</span>
        <span>Tables</span>
        <span>Team, or why it failed</span>
        <span>Asked for</span>
        <span className="text-right">Took</span>
      </div>
      <ul className="m-0 list-none p-0">
        {items.map((run) => (
          <RunRow key={run.run_id} run={run} env={query.env} zone={zone} />
        ))}
      </ul>
      <div className="flex flex-wrap items-center gap-3 border-t border-line px-4 py-3 text-[12.5px] text-muted-foreground">
        <span aria-live="polite">
          {items.length < first.total
            ? `${number(items.length)} of ${counted(first.total, 'run')}`
            : counted(first.total, 'run')}
        </span>
        {next ? (
          <Button
            variant="outline"
            size="sm"
            disabled={state.busy}
            onClick={() => void read()}
          >
            {state.busy ? 'Reading…' : 'Show more'}
          </Button>
        ) : null}
        {state.error ? (
          <span role="alert" className="text-bad-text">
            {state.error}
          </span>
        ) : null}
      </div>
    </>
  )
}
