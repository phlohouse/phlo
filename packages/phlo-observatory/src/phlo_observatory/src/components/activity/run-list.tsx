/** Lists runs, newest first, and reads more as someone asks for them. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getActivityRuns } from '@/lib/data/api/activity'
import { clock, day, span } from '@/lib/time'
import { counted, listed, number, tableName, teamName } from '@/lib/words'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import { cn } from '@/lib/utils'
import { Said } from '@/components/ui/notice'
import type { Column } from '@/components/ui/table'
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

const runColumns = (env: Env, zone: string): Array<Column<ActivityRun>> => [
  {
    key: 'result',
    head: 'Result',
    width: '104px',
    cell: (run) => <StateBadge state={run.state} />,
  },
  {
    key: 'tables',
    head: 'Tables',
    title: (run) => run.tables.join(', '),
    className: 'max-lg:flex-1',
    cell: (run) => (
      <Link
        to="/runs/$runId"
        params={{ runId: run.run_id }}
        search={{ env }}
        className={cn(rowLinkClass, 'font-medium')}
      >
        {runName(run)}
        {run.partition ? (
          <span className="font-normal text-muted-foreground">
            {' '}
            for {run.partition}
          </span>
        ) : null}
      </Link>
    ),
  },
  {
    key: 'why',
    head: 'Team, or why it failed',
    phone: 'line',
    title: (run) => run.reason ?? undefined,
    className: (run) =>
      run.reason ? 'text-bad-text' : 'text-muted-foreground',
    cell: (run) => run.reason ?? run.teams.map(teamName).join(', '),
  },
  {
    key: 'at',
    head: 'Asked for',
    width: '132px',
    className: 'text-muted-foreground tabular-nums',
    cell: (run) =>
      `${day(run.created_at, zone)}, ${clock(run.created_at, zone)}`,
  },
  {
    key: 'took',
    head: 'Took',
    width: '90px',
    kind: 'number',
    className: 'text-muted-foreground',
    cell: (run) =>
      run.duration_seconds === null ? '' : span(run.duration_seconds),
  },
]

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
  return (
    <DataTable
      label="Runs"
      frameless
      stacks
      className="border-t border-line"
      rows={items}
      rowKey={(run) => run.run_id}
      columns={runColumns(query.env, zone)}
      empty="No runs match."
      footer={
        <>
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
            <Said tone="bad" as="span">
              {state.error}
            </Said>
          ) : null}
        </>
      }
    />
  )
}
