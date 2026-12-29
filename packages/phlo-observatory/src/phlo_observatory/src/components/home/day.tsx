/** What the last day was like: the metrics, what was loaded and what ran. */
import { Link } from '@tanstack/react-router'
import { getActivityRuns } from '@/lib/data/api/activity'
import { getSemanticByDay } from '@/lib/data/api/semantic'
import { getTables } from '@/lib/data/api/tables'
import { partsWords } from '@/lib/backfills'
import { homeRest, homeTitle } from '@/lib/home'
import {
  changeWords,
  dayWords,
  dimensionName,
  loadedLately,
  metricWords,
  rowsLoaded,
  usualWords,
} from '@/lib/home-day'
import { runBars, stepTicks } from '@/lib/marks'
import { NO_DOMAIN } from '@/lib/domains'
import { updatedWords } from '@/lib/table-words'
import { moment, span } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { cn } from '@/lib/utils'
import { listed, number, tableName } from '@/lib/words'
import { RunName, stateLabel, stateMark } from '@/components/activity/run-list'
import { RunLink } from '@/components/activity/run-link'
import { Computer } from '@/components/home/computer'
import { LoadMarks } from '@/components/assets/parts'
import { KindMark } from '@/components/phlo/status'
import { Bars } from '@/components/ui/bars'
import { Facts } from '@/components/ui/facts'
import { ColumnBars, StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  Block,
  BlockPair,
  Line,
  Lines,
  PickHeader,
} from '@/components/ui/split'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import type * as React from 'react'
import type { Steps } from '@/components/activity/cause'
import type { Column } from '@/components/ui/table'
import type { Activity } from '@/lib/data/api/activity'
import type { HostHealth } from '@/lib/data/api/host'
import type { SemanticByDay } from '@/lib/data/api/semantic'
import type { ListedTable } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'
import type { HomeView } from '@/lib/home'
import type { ServiceNow } from '@/lib/services'
import type { Short } from '@/lib/system-health'
import type { Read } from '@/lib/use-read'

const shownLoads = 12
const shownRuns = 12
// Bars by hour are mostly empty where a day has only a few runs.
const manyRuns = 100

/** What the day is made of. It is read after the page, which does not wait for it. */
export function useDay(env: Env, domains: Array<string> | null) {
  // Enough to find a few of some domains' tables among everyone's.
  const limit = domains ? 1000 : 200
  return {
    metrics: useRead(['home-metrics', env], () =>
      getSemanticByDay({ data: { env } }),
    ),
    tables: useRead(['home-tables', env, limit], () =>
      getTables({ data: { env, state: 'ready', sort: 'updated', limit } }),
    ),
    runs: useRead(['home-runs', env], () =>
      getActivityRuns({ data: { env, range: '7d' } }),
    ),
  }
}

type DayProps = {
  env: Env
  read: ReturnType<typeof useDay>
  view: HomeView
  activity: Activity
  services: Array<ServiceNow>
  /** How many services are down. */
  down: number
  /** Null when nobody could read how full the computer is. */
  health: HostHealth | null
  /** What the computer is running out of. */
  short: Array<Short>
  /** Whose tables and runs. Null for everyone's. */
  domains: Array<string> | null
  zone: string
}

/** A block whose contents go from edge to edge once they have been read. */
function ReadBlock<T>({
  title,
  aside,
  read,
  lines,
  children,
}: {
  title: string
  aside: React.ReactNode
  read: Read<T>
  lines: number
  children: (value: T) => React.ReactNode
}) {
  return (
    <Block title={title} aside={aside} flush={read.value !== null}>
      <Ready read={read} lines={lines}>
        {children}
      </Ready>
    </Block>
  )
}

function Metrics({ env, read }: DayProps) {
  const found = read.metrics.value?.found
  // Someone who may not query hears nothing about numbers that they cannot have.
  if (found === null) return null
  if (found && !found.metrics.length)
    return (
      <Block title="Your metrics">
        <Said>
          {found.total
            ? 'None of your metrics has a date to count it by. '
            : 'Say once what a number such as revenue means, and it shows here each day. '}
          <Link to="/metrics" search={{ env }}>
            {found.total ? 'Open metrics' : 'Add a metric'}
          </Link>
        </Said>
      </Block>
    )
  return (
    <ReadBlock
      title="Your metrics"
      read={read.metrics}
      lines={6}
      aside={
        <Link to="/metrics" search={{ env }}>
          {found && found.total > found.metrics.length
            ? `All ${number(found.total)}`
            : 'Open metrics'}
        </Link>
      }
    >
      {(answer) =>
        answer.found ? (
          <div
            className={cn(
              'grid border-t border-line-soft',
              answer.found.metrics.length > 1 && 'grid-cols-2',
              answer.found.metrics.length === 3 && '@min-[900px]:grid-cols-3',
              answer.found.metrics.length > 3 && '@min-[900px]:grid-cols-4',
            )}
          >
            {answer.found.metrics.map((metric, index) => (
              <div
                key={metric.name}
                title={metric.description ?? undefined}
                className={cn(
                  'min-w-0 px-3 py-2',
                  index % 2 && 'border-l border-line-soft',
                  index > 1 &&
                    '@max-[900px]:border-t @max-[900px]:border-line-soft @min-[900px]:border-l @min-[900px]:border-line-soft',
                )}
              >
                <Metric metric={metric} today={answer.found?.today ?? ''} />
              </div>
            ))}
          </div>
        ) : null
      }
    </ReadBlock>
  )
}

function Metric({
  metric: { name, label, days, said },
  today,
}: {
  metric: SemanticByDay['metrics'][number]
  today: string
}) {
  const title = label ?? name
  const [first, last] = [days.at(0), days.at(-1)]
  const nameClass = 'truncate text-[12.5px] text-muted-foreground'
  if (!first || !last)
    return (
      <>
        <div className={nameClass}>{title}</div>
        <Said tone={said ? 'warn' : undefined}>
          {said ? `It could not be counted. ${said}` : 'No numbers yet.'}
        </Said>
      </>
    )
  const words = metricWords({ days })
  const on = (at: string) => dayWords(at, today)
  return (
    <>
      <div className={nameClass}>
        {title}, {on(last.day)}
      </div>
      <div className="flex flex-wrap items-baseline gap-x-2">
        <span className="text-lg font-semibold tabular-nums">
          {words(last.value ?? 0)}
        </span>
        <span className="text-[12.5px] text-muted-foreground">
          {changeWords(days, today)}
        </span>
      </div>
      <ColumnBars
        label={`${title} by day`}
        className="mt-1.5 h-10 @min-[900px]:h-16"
        tone="quiet"
        bars={days.map(({ day: at, value }) => ({
          value: Math.max(0, value ?? 0),
          says: `${on(at)}: ${value === null ? 'no rows' : words(value)}`,
        }))}
        ticks={
          days.length > 1
            ? [
                { at: 0, label: dayWords(first.day, first.day) },
                { at: 1, label: dayWords(last.day, last.day) },
              ]
            : []
        }
      />
    </>
  )
}

const muted = (words: string) => (
  <span className="text-muted-foreground">{words}</span>
)

function Rows({ table }: { table: ListedTable }) {
  const rows = rowsLoaded(table)
  // Not every tool says how many rows it built.
  if (!rows)
    return muted(table.kind === 'file' ? 'Written again' : 'Built again')
  return (
    <>
      {number(rows.last)} rows{muted(usualWords(rows))}
    </>
  )
}

function Checks({ table }: { table: ListedTable }) {
  const { checks_passed: passed = 0, checks_failed: failed = 0 } =
    table.loads.at(-1) ?? {}
  if (failed)
    return <span className="text-bad-ink">{number(failed)} failed</span>
  return passed ? `${number(passed)} passed` : muted('None')
}

const loadColumns = (
  env: Env,
  zone: string,
  now: string,
): Array<Column<ListedTable>> => [
  {
    key: 'table',
    head: 'Table',
    className: '@max-two/page:flex-1',
    cell: (table) => (
      <span className="flex min-w-0 items-center gap-2">
        <KindMark kind={table.kind} layer={table.layer} />
        <Link
          to="/assets/$assetId"
          params={{ assetId: table.asset_id }}
          search={{ env }}
          className={cn(rowLinkClass, 'truncate font-mono text-[12.5px]')}
        >
          {tableName(table.asset_id)}
        </Link>
      </span>
    ),
  },
  {
    key: 'rows',
    head: 'Newest load',
    width: '196px',
    phone: 'line',
    className: (table) =>
      cn(
        'tabular-nums @max-two/page:text-[12.5px]',
        rowsLoaded(table)?.odd && 'text-warn-ink',
      ),
    cell: (table) => <Rows table={table} />,
  },
  {
    key: 'checks',
    head: 'Checks',
    width: '84px',
    phone: 'hide',
    cell: (table) => <Checks table={table} />,
  },
  {
    key: 'loads',
    head: 'Loads, 7 days',
    width: '112px',
    phone: 'hide',
    cell: (table) => <LoadMarks table={table} zone={zone} now={now} />,
  },
  {
    key: 'updated',
    head: 'Updated',
    width: '112px',
    className: 'tabular-nums',
    cell: (table) => updatedWords(table, zone, now),
  },
]

function Loaded({ env, read, view, domains, zone, activity }: DayProps) {
  const { odd, tables } = loadedLately(read.tables.value?.items ?? [], domains)
  return (
    <ReadBlock
      title="What was loaded"
      read={read.tables}
      lines={8}
      aside={
        <>
          {odd ? <span>{number(odd)} not as usual, shown first</span> : null}
          <Link to="/assets" search={{ env }}>
            {view.total === 1
              ? 'Open tables'
              : `All ${number(view.total)} tables`}
          </Link>
        </>
      }
    >
      {() =>
        tables.length ? (
          <DataTable
            className="@max-two/page:[&_tbody>tr:nth-child(n+6)]:hidden"
            label="What was loaded"
            frameless
            stacks
            rows={tables.slice(0, shownLoads)}
            rowKey={(table) => table.asset_id}
            columns={loadColumns(env, zone, activity.observed_at)}
          />
        ) : (
          <Said className="px-3 pb-2.5">No table is up to date right now.</Said>
        )
      }
    </ReadBlock>
  )
}

/** The first metric of the last seven days, split the ways it can be. */
function Splits({ read }: DayProps) {
  const found = read.metrics.value?.found
  if (!found?.splits.length) return null
  return (
    // A phone has room for the numbers themselves, not for what they are made of.
    <div className="@max-two/page:hidden">
      <BlockPair>
        {found.splits.map(({ metric, label, dimension, ...split }) => {
          const by = dimensionName(dimension, split.dimension_label)
          const title = `${label ?? metric} by ${by.toLowerCase()}`
          const days =
            found.metrics.find(({ name }) => name === metric)?.days ?? []
          return (
            <Block key={dimension} title={`${title}, 7 days`}>
              <Bars
                label={title}
                rows={split.parts}
                name="name"
                value="value"
                says={metricWords({ days })}
              />
            </Block>
          )
        })}
      </BlockPair>
    </div>
  )
}

export function Day({ steps, ...props }: DayProps & { steps: Steps }) {
  const { view, down, short } = props
  const bad =
    view.problems.length || down || short.some(({ mark }) => mark === 'bad')
  return (
    <>
      <PickHeader
        mark={<StateMark tone={bad ? 'bad' : short.length ? 'warn' : 'ok'} />}
        title={homeTitle(view, down, short)}
        {...steps}
      >
        {homeRest(view)}
      </PickHeader>
      <Metrics {...props} />
      <Loaded {...props} />
      <Splits {...props} />
    </>
  )
}

function LastDay({ env, view, activity, services, zone }: DayProps) {
  const { worked, failed, running, waiting } = activity.runs
  const working = services.filter(({ mark }) => mark === 'ok').length
  const steps = {
    since: activity.buckets_since,
    seconds: activity.bucket_seconds,
  }
  const runs = [
    `${number(worked)} worked`,
    failed ? `${number(failed)} failed` : '',
    `${number(running)} running`,
    waiting ? `${number(waiting)} waiting` : '',
  ].filter(Boolean)
  return (
    <Block title="The last 24 hours">
      <Facts
        keyWidth={72}
        items={[
          [
            'Runs',
            <Link key="runs" to="/runs" search={{ env }}>
              {runs.join(', ')}
            </Link>,
          ],
          [
            'Tables',
            <Link key="tables" to="/assets" search={{ env }}>
              {number(view.fresh)} of {number(view.total)} up to date
            </Link>,
          ],
          [
            'Services',
            <Link key="services" to="/services" search={{ env }}>
              {services.length
                ? `${number(working)} of ${number(services.length)} working`
                : 'None are watched'}
            </Link>,
          ],
        ]}
      />
      {worked + failed > manyRuns ? (
        <div className="mt-2">
          <ColumnBars
            label="Runs by hour"
            tone="quiet"
            className="h-9"
            bars={runBars(activity.buckets, steps, zone)}
            ticks={stepTicks(activity.buckets.length, steps, zone)}
          />
        </div>
      ) : null}
    </Block>
  )
}

/** After a name, and nothing for what is in no domain. */
const InDomains = ({ names }: { names: Array<string> }) => {
  const known = names.filter((name) => name !== NO_DOMAIN)
  return known.length ? (
    <span className="text-text-3"> {listed(known)}</span>
  ) : null
}

function LatestRuns({ env, read, domains, activity, zone }: DayProps) {
  return (
    <ReadBlock
      title="Latest runs"
      read={read.runs}
      lines={8}
      aside={
        <Link to="/runs" search={{ env }}>
          All runs
        </Link>
      }
    >
      {({ items }) => {
        const runs = items
          .filter(
            (run) => !domains || run.domains.some((t) => domains.includes(t)),
          )
          .slice(0, shownRuns)
        if (!runs.length)
          return (
            <Said className="px-3 pb-2.5">Nothing ran in the last 7 days.</Said>
          )
        return (
          <div className="border-t border-line-soft @max-two/page:[&_li:nth-child(n+6)]:hidden">
            <Lines label="Latest runs" lined>
              {runs.map((run) => (
                <Line
                  key={run.run_id}
                  mark={<StateMark tone={stateMark[run.state]} />}
                  aside={
                    <span className="flex text-[12.5px] tabular-nums">
                      {run.state === 'worked' && run.duration_seconds !== null
                        ? span(run.duration_seconds)
                        : stateLabel[run.state]}
                      <span className="w-[92px] text-right">
                        {moment(
                          run.started_at ?? run.created_at,
                          zone,
                          activity.observed_at,
                        )}
                      </span>
                    </span>
                  }
                >
                  <RunLink
                    env={env}
                    run={run}
                    title={run.tables.join(', ')}
                    className="text-foreground hover:text-link"
                  >
                    <RunName run={run} />
                    <InDomains names={run.domains} />
                    {run.backfill ? (
                      <span className="text-text-3">
                        {' '}
                        for {partsWords(run.backfill)}
                      </span>
                    ) : null}
                  </RunLink>
                </Line>
              ))}
            </Lines>
          </div>
        )
      }}
    </ReadBlock>
  )
}

/** What stays in view beside whatever is picked. */
export function DaySide(props: DayProps) {
  return (
    <>
      <LastDay {...props} />
      <LatestRuns {...props} />
      <Computer
        env={props.env}
        health={props.health}
        zone={props.zone}
        now={props.activity.observed_at}
      />
    </>
  )
}

/** One below the other, where there is no room beside the list. */
export function DayInFull(props: DayProps) {
  return (
    <div className="border-t border-line">
      <Metrics {...props} />
      <Loaded {...props} />
      <DaySide {...props} />
    </div>
  )
}
