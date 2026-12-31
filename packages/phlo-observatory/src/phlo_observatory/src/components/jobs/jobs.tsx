/** The jobs of a lakehouse as a list, with how each one went lately. */
import { counted, number } from '@/lib/words'
import { moment, span } from '@/lib/time'
import { stateLabel, stateMark } from '@/components/activity/run-list'
import { Marks, PLACES, StateMark } from '@/components/ui/marks'
import { DataTable, RowButton } from '@/components/ui/table'
import type { ColumnBar, Mark } from '@/components/ui/marks'
import type { Column } from '@/components/ui/table'
import type { RunState } from '@/lib/data/api/activity'
import type { ApiRun, getJobs } from '@/lib/data/api/jobs'

export type Job = Awaited<ReturnType<typeof getJobs>>['jobs'][number]
/** A job with its runs, the newest first. */
export type JobRow = { job: Job; runs: Array<ApiRun> }

/** Whether all that a job updates is turned off, so that nothing starts it. */
export const allOff = (job: Pick<Job, 'selected_assets' | 'turned_off'>) =>
  job.turned_off.length > 0 &&
  job.turned_off.length === job.selected_assets.length

export function stateOf({ status }: Pick<ApiRun, 'status'>): RunState {
  if (status === 'SUCCESS') return 'worked'
  if (status === 'FAILURE') return 'failed'
  if (status === 'CANCELED') return 'cancelled'
  return status === 'STARTED' || status === 'CANCELING' ? 'running' : 'waiting'
}

const began = ({ started_at }: ApiRun) =>
  started_at === null ? 0 : Date.parse(started_at)

/**
 * The runs, the newest first. Those of a load of many days can all be created at once: the
 * latest of them is then the one that began last, and those that still wait come after it.
 */
export const newestFirst = (runs: Array<ApiRun>) =>
  runs.toSorted(
    (a, b) =>
      Date.parse(b.created_at) - Date.parse(a.created_at) ||
      began(b) - began(a),
  )

/** How long its runs that worked take on average, or null when none did. */
export function usually(runs: Array<ApiRun>) {
  const took = runs.flatMap((run) =>
    run.duration_seconds === null || stateOf(run) !== 'worked'
      ? []
      : [run.duration_seconds],
  )
  return took.length
    ? took.reduce((sum, seconds) => sum + seconds, 0) / took.length
    : null
}

const words = (run: ApiRun, zone: string, now: string) =>
  `${moment(run.created_at, zone, now)}: ${stateLabel[stateOf(run)].toLowerCase()}`

const lately = (runs: Array<ApiRun>) => runs.slice(0, PLACES).toReversed()

const runMarks = (
  runs: Array<ApiRun>,
  zone: string,
  now: string,
): Array<Mark> =>
  lately(runs).map((run) => ({
    tone: stateMark[stateOf(run)],
    says: words(run, zone, now),
  }))

/** How long each of the last runs took. */
export const tookBars = (
  runs: Array<ApiRun>,
  zone: string,
  now: string,
): Array<ColumnBar & { runId: string }> =>
  lately(runs).map((run) => {
    const took = run.duration_seconds ?? 0
    return {
      runId: run.run_id,
      value: took,
      bad: stateOf(run) === 'failed' ? took : 0,
      says: `${words(run, zone, now)}${took ? `, after ${span(took)}` : ''}`,
    }
  })

export function runsWords(runs: Array<ApiRun>) {
  const last = runs.slice(0, PLACES)
  if (!last.length) return 'It has not run yet'
  const failed = last.filter((run) => stateOf(run) === 'failed').length
  return `${counted(last.length, 'run')}, ${failed ? `${number(failed)} failed` : 'none failed'}`
}

const domainColumn: Column<JobRow> = {
  key: 'domain',
  head: 'Domain',
  width: '92px',
  phone: 'hide',
  className: 'text-muted-foreground',
  title: ({ job }) => job.domains.join(', '),
  cell: ({ job }) => job.domains.join(', '),
}

const columns = (
  zone: string,
  now: string,
  hasDomains: boolean,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<JobRow>> => [
  {
    key: 'job',
    head: 'Job',
    title: ({ job }) => `${job.name} (${job.id})`,
    className: '@max-two/page:flex-1',
    cell: ({ job, runs: [latest] }) => (
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={latest ? stateMark[stateOf(latest)] : 'none'} />
        <RowButton
          onClick={() => onPick(job.id)}
          aria-current={job.id === picked ? 'true' : undefined}
        >
          {job.name}
        </RowButton>
      </span>
    ),
  },
  ...(hasDomains ? [domainColumn] : []),
  {
    key: 'runs',
    head: 'Last 24 runs',
    width: '136px',
    cell: ({ runs }) => (
      <Marks label={runsWords(runs)} marks={runMarks(runs, zone, now)} />
    ),
  },
  {
    key: 'latest',
    head: 'Last run',
    width: '92px',
    className: ({ runs: [latest] }) =>
      latest && stateOf(latest) === 'failed'
        ? 'text-bad-text'
        : 'text-muted-foreground',
    cell: ({ runs: [latest] }) =>
      latest ? moment(latest.created_at, zone, now) : 'Never',
  },
  {
    key: 'takes',
    head: 'Takes',
    width: '64px',
    kind: 'number',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: ({ runs }) => {
      const takes = usually(runs)
      return takes === null ? null : span(takes)
    },
  },
]

export function JobRows({
  rows,
  zone,
  now,
  picked,
  onPick,
  empty,
}: {
  rows: Array<JobRow>
  zone: string
  now: string
  picked: string | undefined
  onPick: (id: string) => void
  empty: string
}) {
  return (
    <DataTable
      label="Jobs"
      frameless
      stacks
      rows={rows}
      rowKey={({ job }) => job.id}
      isSelected={({ job }) => job.id === picked}
      columns={columns(
        zone,
        now,
        new Set(rows.flatMap(({ job }) => job.domains)).size > 1,
        picked,
        onPick,
      )}
      empty={empty}
      footer={rows.length ? counted(rows.length, 'job') : undefined}
    />
  )
}
