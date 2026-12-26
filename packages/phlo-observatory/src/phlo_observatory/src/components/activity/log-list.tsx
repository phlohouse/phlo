/** What runs and services wrote, as a list, and one of its lines in full beside it. */
import { Link } from '@tanstack/react-router'
import { clockSeconds, day, moment } from '@/lib/time'
import { cn } from '@/lib/utils'
import {
  counted,
  number,
  tableName,
  tablesAndFiles,
  teamName,
} from '@/lib/words'
import { FewLines } from '@/components/activity/few-lines'
import { buttonVariants } from '@/components/ui/button'
import { Facts } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Block, PickHeader } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { Fact } from '@/components/ui/facts'
import type { MarkTone } from '@/components/ui/marks'
import type { Column } from '@/components/ui/table'
import type { ActivityLogs } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

/** Something unusual, or a line that was written once or often. */
type LogRow = {
  id: string
  at: string
  tone: MarkTone
  what: string
  from: string
  text: string
  /** Every word of it, for the pane. */
  full: string
  count: number
  runId: string | null
  reasonId: string | null
  teams: Array<string>
  /** When it was first written, for a line that was written often. */
  since?: string
  /** Its line does not say when it was written. */
  about?: boolean
}

const kinds: Record<string, { what: string; tone: MarkTone }> = {
  failed: { what: 'Failed', tone: 'bad' },
  error: { what: 'Error', tone: 'bad' },
  down: { what: 'Went down', tone: 'bad' },
  unhealthy: { what: 'Not healthy', tone: 'bad' },
  stopped: { what: 'Stopped', tone: 'bad' },
  restarted: { what: 'Restarted', tone: 'warn' },
  changed: { what: 'Changed', tone: 'warn' },
  silent: { what: 'Went quiet', tone: 'warn' },
  new: { what: 'New', tone: 'warn' },
}

const levels: Record<
  ActivityLogs['entries'][number]['level'],
  { what: string; tone: MarkTone }
> = {
  error: { what: 'Error', tone: 'bad' },
  warning: { what: 'Warning', tone: 'warn' },
  info: { what: 'Info', tone: 'none' },
  debug: { what: 'Debug', tone: 'none' },
}

/** The page reads itself again, so a row is known by what it says and not by its place. */
function identified(rows: Array<Omit<LogRow, 'id'>>): Array<LogRow> {
  const seen = new Map<string, number>()
  return rows.map((row) => {
    const said = `${row.at}|${row.from}|${row.what}`
    const again = seen.get(said) ?? 0
    seen.set(said, again + 1)
    return { ...row, id: again ? `${said}|${again}` : said }
  })
}

/** What failed says which tables it stopped, and its title says more than what was written. */
function whatFailed({
  subject,
  text,
  tables,
  table_count: count,
  file_count: files,
}: ActivityLogs['unusual'][number]) {
  if (!count) return { ...namedApart(subject, text), full: text }
  const from =
    count === 1 && tables[0]
      ? tableName(tables[0])
      : tablesAndFiles(count, files)
  const said = `${from}: `
  return {
    from,
    text: subject.startsWith(said) ? subject.slice(said.length) : subject,
    full: text,
  }
}

/** A failed step can be named after what it wrote, such as "orders: no rows". */
function namedApart(subject: string, text: string) {
  const at = text.indexOf(': ')
  return subject === text && at > 0
    ? { from: text.slice(0, at), text: text.slice(at + 2) }
    : { from: tableName(subject), text }
}

export const unusualRows = ({ unusual }: ActivityLogs) =>
  identified(
    unusual.map((item) => ({
      ...(kinds[item.kind] ?? { what: item.kind, tone: 'warn' }),
      at: item.at,
      about: !item.dated,
      ...whatFailed(item),
      count: item.count,
      runId: item.run_id,
      reasonId: item.reason_id,
      teams: item.teams,
    })),
  )

export const lineRows = ({ entries }: ActivityLogs) =>
  identified(
    entries.map((entry) => ({
      ...levels[entry.level],
      at: entry.at,
      from:
        entry.source_count > 1
          ? counted(entry.source_count, 'table')
          : tableName(entry.source),
      text: entry.text,
      full: entry.text,
      count: entry.count,
      runId: entry.run_id,
      reasonId: null,
      teams: entry.teams,
      since: entry.first_at,
      about: !entry.dated,
    })),
  )

/** Today's lines say when to the second. Older ones need their day more. */
const when = (at: string, zone: string, now: string) =>
  day(at, zone) === day(now, zone)
    ? clockSeconds(at, zone)
    : moment(at, zone, now)

const columns = (
  zone: string,
  now: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<LogRow>> => [
  {
    key: 'at',
    head: 'When',
    width: '104px',
    className: 'text-muted-foreground tabular-nums',
    cell: (row) => (
      <time dateTime={row.at}>
        {row.about
          ? `About ${moment(row.at, zone, now)}`
          : when(row.at, zone, now)}
      </time>
    ),
  },
  {
    key: 'what',
    head: 'What',
    width: '104px',
    className: ({ tone }) => tone === 'bad' && 'text-bad-text',
    cell: (row) => (
      <span className="flex items-center gap-2">
        <StateMark tone={row.tone} />
        {row.what}
      </span>
    ),
  },
  {
    key: 'from',
    head: 'From',
    width: '190px',
    title: (row) => row.from,
    className: 'font-medium',
    cell: (row) => row.from,
  },
  {
    key: 'text',
    head: 'What it wrote',
    phone: 'line',
    title: (row) => row.text,
    cell: (row) => (
      <RowButton
        onClick={() => onPick(row.id)}
        aria-current={row.id === picked ? 'true' : undefined}
        className="font-mono text-[12.5px]"
      >
        {row.text}
      </RowButton>
    ),
  },
  {
    key: 'count',
    head: 'Times',
    width: '64px',
    kind: 'number',
    phone: 'hide',
    className: 'text-muted-foreground',
    cell: (row) => (row.count > 1 ? number(row.count) : null),
  },
]

export function LogRows({
  label,
  rows,
  zone,
  now,
  picked,
  onPick,
  empty,
}: {
  label: string
  rows: Array<LogRow>
  zone: string
  now: string
  picked: string | undefined
  onPick: (id: string) => void
  empty: string
}) {
  return (
    <DataTable
      label={label}
      frameless
      stacks
      rows={rows}
      rowKey={({ id }) => id}
      isSelected={({ id }) => id === picked}
      columns={columns(zone, now, picked, onPick)}
      empty={empty}
    />
  )
}

/** A line in full, and what its run wrote around it. */
export function LogPane({
  env,
  row,
  zone,
  now,
  ...steps
}: Steps & { env: Env; row: LogRow; zone: string; now: string }) {
  const facts: Array<Fact> = [
    ['From', row.from],
    [
      'When',
      row.about
        ? `About ${moment(row.at, zone, now)}. The line does not say.`
        : moment(row.at, zone, now),
    ],
  ]
  if (row.count > 1)
    facts.push([
      row.reasonId ? 'Runs that failed' : 'Times',
      row.since
        ? `${number(row.count)}, first ${moment(row.since, zone, now)}`
        : number(row.count),
    ])
  if (row.teams.length)
    facts.push(['Teams', row.teams.map(teamName).join(', ')])
  return (
    <>
      <PickHeader
        mark={<StateMark tone={row.tone} />}
        title={row.what}
        {...steps}
        actions={
          row.reasonId ? (
            <Link
              to="/runs/causes/$causeId"
              params={{ causeId: row.reasonId }}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              See why
            </Link>
          ) : row.runId ? (
            <Link
              to="/runs/$runId"
              params={{ runId: row.runId }}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Open the run
            </Link>
          ) : null
        }
      />
      <Block title="What it wrote">
        <p
          className={cn(
            'm-0 font-mono text-[12.5px] whitespace-pre-wrap [overflow-wrap:anywhere]',
            row.tone === 'bad' && 'text-bad-text',
          )}
        >
          {row.full}
        </p>
      </Block>
      <Block title="About it">
        <Facts keyWidth={64} items={facts} />
      </Block>
      {row.runId ? (
        <FewLines
          key={row.runId}
          env={env}
          runId={row.runId}
          title="From the log of the run"
          otherwise="phlo kept no lines of this run."
          zone={zone}
        />
      ) : null}
    </>
  )
}
