/** All runs: who ran what and when, and what happened to one of them beside the list. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { PlayIcon, XIcon } from 'lucide-react'
import { z } from 'zod'
import {
  getRunsPage,
  rangeSchema,
  runStateSchema,
} from '@/lib/data/api/activity'
import {
  doneWords,
  goingMark,
  partsWords,
  percentDone,
  stretchWords,
} from '@/lib/backfills'
import { runBars, stepSpan, stepTicks } from '@/lib/marks'
import { rangeOptions, rangeWords } from '@/lib/range'
import { clock, day, moment, span, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import { counted, number, teamName } from '@/lib/words'
import { BackfillPane } from '@/components/activity/backfill'
import { RunPane } from '@/components/activity/run'
import {
  RunName,
  stateLabel,
  stateMark,
  useMoreRuns,
} from '@/components/activity/run-list'
import { SearchBox } from '@/components/activity/search-box'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { ColumnBars, StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { ListPad, Split, usePicked } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import { Segmented } from '@/components/ui/toggle-group'
import type { Steps } from '@/components/activity/cause'
import type { Column } from '@/components/ui/table'
import type { Activity, ActivityRun, RunState } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

const searchSchema = z.object({
  range: rangeSchema.catch('24h').default('24h'),
  state: runStateSchema.optional().catch(undefined),
  team: z.string().optional(),
  reason: z.string().optional(),
  q: z.string().optional(),
  start: z.string().optional(),
  end: z.string().optional(),
  /** The run beside the list. */
  pick: z.string().optional().catch(undefined),
})
type RunsSearch = Partial<z.infer<typeof searchSchema>>

export const Route = createFileRoute('/_app/runs/')({
  validateSearch: searchSchema,
  loaderDeps: ({ search: { pick: _pick, ...search } }) => search,
  loader: ({ deps }) => getRunsPage({ data: deps }),
  staleTime: 10_000,
  head: () => ({ meta: [{ title: 'Runs · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: RunsPage,
})

const unfiltered: RunsSearch = {
  state: undefined,
  team: undefined,
  reason: undefined,
  q: undefined,
  start: undefined,
  end: undefined,
}

function RunsPage() {
  const { activity, runs } = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const { pick, ...query } = search
  const { env, range } = query
  const listing = useMoreRuns(runs, query)
  const set = (next: RunsSearch, replace = true) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace,
      resetScroll: false,
    })
  const narrow = (next: RunsSearch) => set({ pick: undefined, ...next })
  const open = (id: string) => set({ pick: id }, pick !== undefined)
  const picking = usePicked(listing.items, rowId, pick, open)
  useRefresh(activity.runs.running ? 10 : 30)
  const total = Object.values(activity.runs).reduce(
    (sum, some) => sum + some,
    0,
  )
  return (
    <>
      <PageHeader
        title="Runs"
        views={
          <States
            activity={activity}
            total={total}
            state={query.state}
            onPick={narrow}
          />
        }
        actions={
          <>
            <Segmented
              aria-label="How far back to look"
              value={range}
              onValueChange={(value) =>
                narrow({ range: value, start: undefined, end: undefined })
              }
              options={rangeOptions}
            />
            <Link to="/pipelines" search={{ env }} className={buttonVariants()}>
              <PlayIcon /> Run something
            </Link>
          </>
        }
      />
      <Split
        name="runs"
        picked={pick !== undefined}
        list={
          <>
            <Over activity={activity} search={query} onPick={narrow} />
            <Filters activity={activity} search={query} onPick={narrow} />
            {activity.complete ? null : (
              <Said tone="info" className="border-b border-line px-3 py-1.5">
                There were more runs than phlo keeps at hand, so the oldest are
                left out.
              </Said>
            )}
            <RunRows
              total={runs.total}
              listing={listing}
              now={activity.observed_at}
              picked={picking.id}
              onPick={open}
              empty={
                total
                  ? 'No runs match.'
                  : `Nothing ran ${rangeWords[range]}. Runs show up here as soon as something starts one.`
              }
            />
          </>
        }
        detail={
          picking.id === undefined ? (
            <EmptyState
              className="m-6"
              title={total ? 'No runs match' : 'Nothing has run here yet'}
              action={
                total ? (
                  <Button variant="link" onClick={() => narrow(unfiltered)}>
                    Show every run
                  </Button>
                ) : undefined
              }
            >
              {total
                ? null
                : 'Start a job, or open a table and choose Update now.'}
            </EmptyState>
          ) : (
            <Picked
              key={picking.id}
              env={env}
              id={picking.id}
              previous={picking.previous}
              next={picking.next}
              onBack={() => set({ pick: undefined })}
            />
          )
        }
      />
    </>
  )
}

const loadPrefix = 'load:'
/** A load of many days is one row, whichever of its runs it is on. */
const rowId = (run: ActivityRun) =>
  run.backfill ? `${loadPrefix}${run.backfill.id}` : run.run_id

function Picked({ id, ...props }: Steps & { env: Env; id: string }) {
  return id.startsWith(loadPrefix) ? (
    <BackfillPane id={id.slice(loadPrefix.length)} {...props} />
  ) : (
    <RunPane id={id} {...props} />
  )
}

/** All runs, or those that went one way. */
function States({
  activity: { runs },
  total,
  state,
  onPick,
}: {
  activity: Activity
  total: number
  state?: RunState
  onPick: (next: RunsSearch) => void
}) {
  const shown = runStateSchema.options.filter(
    (each) =>
      each === state || each === 'failed' || (each !== 'worked' && runs[each]),
  )
  return (
    <Segmented
      aria-label="Which runs to show"
      value={state ?? 'all'}
      onValueChange={(value) =>
        onPick({ state: value === 'all' ? undefined : value })
      }
      options={[
        { value: 'all', label: `All ${number(total)}` },
        ...shown.map((each) => ({
          value: each,
          label: `${stateLabel[each]} ${number(runs[each])}`,
        })),
      ]}
    />
  )
}

type ListProps = {
  activity: Activity
  search: Omit<z.infer<typeof searchSchema>, 'pick'>
  onPick: (next: RunsSearch) => void
}

/** How many runs there were over the time looked at, and how many of them failed. */
function Over({ activity, search, onPick }: ListProps) {
  const zone = useTimeZone()
  const steps = {
    since: activity.buckets_since,
    seconds: activity.bucket_seconds,
  }
  const start = search.start && Date.parse(search.start)
  const picked = activity.buckets.findIndex(
    (_, index) => Date.parse(stepSpan(steps, index).start) === start,
  )
  return (
    <ListPad className="border-b border-line">
      <ColumnBars
        label={`Runs ${rangeWords[search.range]}`}
        tone="quiet"
        className="h-8"
        bars={runBars(activity.buckets, steps, zone)}
        ticks={stepTicks(activity.buckets.length, steps, zone)}
        picked={picked}
        onPick={(index) =>
          onPick(
            index === picked
              ? { start: undefined, end: undefined }
              : stepSpan(steps, index),
          )
        }
      />
    </ListPad>
  )
}

function Filters({ activity, search, onPick }: ListProps) {
  const zone = useTimeZone()
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
      <SearchBox
        key={search.range}
        value={search.q ?? ''}
        onChange={(q) => onPick({ q: q || undefined })}
        className="w-full min-w-32 @min-[40rem]/page:flex-1"
      />
      <Select
        aria-label="Team"
        className="w-[112px]"
        value={search.team ?? ''}
        onValueChange={(team) => onPick({ team: team || undefined })}
        options={[
          { value: '', label: 'Every team' },
          ...activity.teams
            .map(({ team }) => ({ value: team, label: teamName(team) }))
            .sort((a, b) => a.label.localeCompare(b.label)),
        ]}
      />
      {activity.reasons.length || search.reason ? (
        <Select
          aria-label="Why it failed"
          className="w-[128px]"
          value={search.reason ?? ''}
          onValueChange={(reason) => onPick({ reason: reason || undefined })}
          options={[
            { value: '', label: 'Any reason' },
            ...activity.reasons.map((reason) => ({
              value: reason.id,
              label: `${reason.title}, ${number(reason.run_count)}`,
            })),
          ]}
        />
      ) : null}
      {search.start ? (
        <Button
          variant="secondary"
          onClick={() => onPick({ start: undefined, end: undefined })}
        >
          {day(search.start, zone)}, {clock(search.start, zone)}
          {search.end ? ` to ${clock(search.end, zone)}` : ''}
          <XIcon aria-label="Show every time" />
        </Button>
      ) : null}
    </div>
  )
}

const runColumns = (
  zone: string,
  now: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<ActivityRun>> => [
  {
    key: 'result',
    head: 'Result',
    width: '92px',
    className: (run) => run.state === 'failed' && 'text-bad-text',
    cell: (run) => (
      <span className="flex items-center gap-2">
        <StateMark
          tone={
            run.backfill && run.state === 'running'
              ? goingMark(run.backfill)
              : stateMark[run.state]
          }
        />
        {run.backfill && run.state === 'running'
          ? percentDone(run.backfill)
          : stateLabel[run.state]}
      </span>
    ),
    title: (run) => (run.backfill ? doneWords(run.backfill) : undefined),
  },
  {
    key: 'tables',
    head: 'What it updates',
    title: (run) =>
      `${run.tables.join(', ') || run.job_id}${run.backfill ? ` for ${partsWords(run.backfill)}, ${stretchWords(run.backfill)}` : ''}`,
    className: '@max-two/page:flex-1',
    cell: (run) => (
      <RowButton
        onClick={() => onPick(rowId(run))}
        aria-current={rowId(run) === picked ? 'true' : undefined}
        className={cn(run.tables.length && 'font-mono text-[12.5px]')}
      >
        <RunName run={run} />
        {run.partition || run.backfill ? (
          <span className="font-sans text-muted-foreground">
            {run.backfill
              ? `, ${partsWords(run.backfill)}`
              : ` for ${run.partition}`}
          </span>
        ) : null}
      </RowButton>
    ),
  },
  {
    key: 'team',
    head: 'Team',
    width: '88px',
    phone: 'hide',
    title: (run) => run.teams.map(teamName).join(', '),
    className: 'text-text-3',
    cell: (run) => run.teams.map(teamName).join(', '),
  },
  {
    key: 'at',
    head: 'At',
    width: '64px',
    kind: 'number',
    title: (run) =>
      `${day(run.created_at, zone)}, ${clock(run.created_at, zone)}`,
    className: 'text-text-3',
    cell: (run) =>
      // Within a day the clock says enough.
      Date.parse(now) - Date.parse(run.created_at) < 86_400_000
        ? clock(run.created_at, zone)
        : moment(run.created_at, zone, now).split(',')[0],
  },
  {
    key: 'took',
    head: 'Took',
    width: '74px',
    kind: 'number',
    className: 'text-text-3',
    cell: (run) =>
      run.duration_seconds === null ? '' : span(run.duration_seconds),
  },
]

function RunRows({
  total,
  listing,
  now,
  picked,
  onPick,
  empty,
}: {
  total: number
  listing: ReturnType<typeof useMoreRuns>
  now: string
  picked: string | undefined
  onPick: (id: string) => void
  empty: string
}) {
  const zone = useTimeZone()
  const { items, more, busy, error } = listing
  return (
    <DataTable
      label="Runs"
      stacks
      fills
      rows={items}
      rowKey={rowId}
      isSelected={(run) => rowId(run) === picked}
      columns={runColumns(zone, now, picked, onPick)}
      empty={empty}
      footer={
        <>
          <span aria-live="polite">
            {items.length < total
              ? `${number(items.length)} of ${counted(total, 'run')}`
              : counted(total, 'run')}
          </span>
          {error ? (
            <Said tone="bad" as="span">
              {error}
            </Said>
          ) : null}
          {more ? (
            <Button
              variant="outline"
              size="sm"
              className="ml-auto"
              disabled={busy}
              onClick={more}
            >
              {busy ? 'Reading…' : 'Show more'}
            </Button>
          ) : null}
        </>
      }
    />
  )
}
