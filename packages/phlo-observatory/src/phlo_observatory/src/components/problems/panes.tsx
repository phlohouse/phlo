/** One problem, beside Home's list: a check that fails, a table that is late, or what a person reported. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getAssetChecks, getAssetDetail } from '@/lib/data/api/assets'
import { getChangesBefore, getFailingRows } from '@/lib/data/api/problems'
import { getTableMap } from '@/lib/data/api/tables'
import { rowsTitle } from '@/lib/marks'
import { cellText, checksOf, freshness, rightness } from '@/lib/table-facts'
import { ago, lasting, moment, useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { are, counted, number, tableName } from '@/lib/words'
import { LateAfterOf } from '@/components/assets/late-after'
import { NearLines, RowsByLoad } from '@/components/assets/parts'
import { TableDialogs } from '@/components/assets/view'
import { SolveDialog } from '@/components/problems/dialogs'
import { CreateIssue } from '@/components/problems/issues'
import { OnIt } from '@/components/problems/on-it'
import { ReportMark, nameInside, nameOf } from '@/components/problems/people'
import { useProblem, useProblemChange } from '@/components/problems/use-problem'
import { ActionButton } from '@/components/phlo/action-button'
import { IfPage } from '@/components/phlo/if-page'
import { Button } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { ColumnBars, StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  BackToList,
  Block,
  BlockPair,
  Line,
  Lines,
  ListPad,
  PickHeader,
} from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { Fact } from '@/components/ui/facts'
import type { TableAbout } from '@/lib/data/api/tables'
import type { ProblemDetail } from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'

type PaneProps = Steps & { env: Env; problem: ProblemDetail; now: string }

/** Reads a problem, for the pane beside a list. */
export function ProblemPane({
  env,
  id,
  now,
  ...steps
}: Steps & { env: Env; id: string; now: string }) {
  const read = useProblem(env, id)
  if (!read.value)
    return (
      <ListPad>
        <BackToList onBack={steps.onBack} />
        <Ready read={read} lines={8}>
          {() => null}
        </Ready>
      </ListPad>
    )
  const Pane = panes[read.value.kind]
  return <Pane env={env} problem={read.value} now={now} {...steps} />
}

const TableLink = ({ env, id }: { env: Env; id: string }) => (
  <Link
    to="/assets/$assetId"
    params={{ assetId: id }}
    search={{ env }}
    title={id}
    className="font-mono text-[12.5px]"
  >
    {tableName(id)}
  </Link>
)

/** What is known of the one table that a problem is about. */
function useTable(env: Env, id: string) {
  const { value } = useRead(['asset', env, id], () =>
    getAssetDetail({ data: { env, id, tab: 'overview' } }),
  )
  return {
    page: value,
    about: value?.kind === 'overview' ? value.about : null,
  }
}

const markOfEnd = ({ ended_at }: ProblemDetail, open: React.ReactNode) =>
  ended_at ? <StateMark tone="ok" /> : open

function checkFacts(
  problem: ProblemDetail,
  next: string | null,
  zone: string,
  now: string,
): Array<Fact> {
  const [table] = problem.all_tables
  const { failed_rows: failed, all_rows: all, times, ended_at: ended } = problem
  return [
    ['Table', <TableLink key="table" env={problem.env} id={table} />],
    [
      ended ? 'Rows that failed' : 'Rows that fail',
      failed === null
        ? 'Not known'
        : all === null
          ? number(failed)
          : `${number(failed)} of ${number(all)}`,
    ],
    [
      ended ? 'It began' : 'Since',
      `${moment(problem.began_at, zone, now)}${times ? `, ${counted(times, 'load')}` : ''}`,
    ],
    ended
      ? ['It took', lasting(problem.began_at, ended)]
      : [
          'Next check',
          next
            ? `${moment(next, zone, now)}, after its load`
            : 'After its next load',
        ],
  ]
}

function CheckPane({ env, problem, now, ...steps }: PaneProps) {
  const zone = useTimeZone()
  const [table] = problem.all_tables
  const { about } = useTable(env, table)
  const { busy, error, change } = useProblemChange(env, problem.id)
  const { failed_rows: failed, ended_at: ended, check_sql: sql } = problem
  return (
    <>
      <PickHeader
        mark={markOfEnd(problem, <StateMark tone="warn" />)}
        title={problem.title}
        {...steps}
        actions={
          <>
            <CreateIssue env={env} problem={problem} />
            {!ended && sql ? (
              <ActionButton
                operation="v1_problem_check"
                disabled={Boolean(busy)}
                onClick={() => void change({ do: 'check' })}
              >
                {busy === 'check' ? 'Checking…' : 'Check it again'}
              </ActionButton>
            ) : null}
          </>
        }
      >
        {ended
          ? `A check on ${tableName(table)} failed. It passes again.`
          : `A check on ${tableName(table)} fails. It doesn’t stop the load, so people see ${failed === 1 ? 'this row' : 'these rows'}.`}
      </PickHeader>
      {error ? (
        <ListPad>
          <Said tone="bad">{error}</Said>
        </ListPad>
      ) : null}
      <FactStrip
        items={checkFacts(problem, about?.next_at ?? null, zone, now)}
      />
      <OnIt env={env} problem={problem} now={now} />
      <ToCheck
        over={Boolean(ended)}
        what={[
          [
            'The rows are wrong',
            'Correct them where they come from. The next load checks them again.',
          ],
          [
            'The rows are fine',
            'Change the check. Its rule is in the project’s files.',
          ],
        ]}
      >
        <Block title={`Rows that ${ended ? 'failed' : 'fail'}, by load`}>
          <FailingByLoad env={env} problem={problem} zone={zone} now={now} />
        </Block>
      </ToCheck>
      {!ended && failed !== 0 ? <FailingRows env={env} sql={sql} /> : null}
    </>
  )
}

/** What was found, beside what it can be and what to do then while it goes on. */
const ToCheck = ({
  over,
  what,
  children,
}: {
  over: boolean
  what: ReadonlyArray<readonly [title: string, says: React.ReactNode]>
  children: React.ReactNode
}) =>
  over ? (
    children
  ) : (
    <BlockPair>
      {children}
      <Block title="What to check">
        <ol className="m-0 flex list-decimal flex-col gap-1.5 pl-5 marker:text-muted-foreground">
          {what.map(([title, says]) => (
            <li key={title} className="pl-1">
              <span className="font-medium">{title}.</span> {says}
            </li>
          ))}
        </ol>
      </Block>
    </BlockPair>
  )

const at = (timestamp: string) => new Date(timestamp).getTime()

function FailingByLoad({
  env,
  problem,
  zone,
  now,
}: Omit<PaneProps, keyof Steps> & { zone: string }) {
  const [table] = problem.all_tables
  const read = useRead(['checks', env, table], () =>
    getAssetChecks({ data: { env, id: table } }),
  )
  return (
    <Ready read={read}>
      {(checks) => {
        const { check, ended_at: ended } = problem
        const history = (
          checksOf(checks).find(({ name }) => name === check)?.history ?? []
        ).filter(({ timestamp }) => !ended || at(timestamp) <= at(ended))
        if (!history.length)
          return <Said>No load has kept how many rows failed.</Said>
        const bars = history.map(({ timestamp, passed, metadata }) => {
          const wrong = metadata.find(({ label }) => label === 'failed_count')
          const rows = typeof wrong?.value === 'number' ? wrong.value : 0
          const when = moment(timestamp, zone, now)
          return {
            value: passed ? 0 : Math.max(rows, 1),
            says: passed
              ? `${when}: passed`
              : `${when}: ${rows ? counted(rows, 'row') : 'failed'}`,
          }
        })
        const every = Math.max(4, Math.ceil(bars.length / 4))
        return (
          <ColumnBars
            label={`Rows that fail in the last ${counted(bars.length, 'check')}`}
            tone="bad"
            bars={bars}
            ticks={history.flatMap(({ timestamp }, index) =>
              index % every
                ? []
                : [
                    {
                      at: index / bars.length,
                      label: moment(timestamp, zone, now),
                    },
                  ],
            )}
          />
        )
      }}
    </Ready>
  )
}

/** A few of the rows that fail now, with the way to see all of them. */
function FailingRows({ env, sql }: { env: Env; sql: string | null }) {
  const read = useRead(
    ['failing-rows', env, sql],
    () => getFailingRows({ data: { env, sql: sql ?? '' } }),
    sql !== null,
    // Reading them is a query, so not each time that the page looks again.
    { withPage: false },
  )
  if (!sql)
    return (
      <Block title="The rows">
        <Said>
          Only a load can run this check, so phlo can’t show its rows.
        </Said>
      </Block>
    )
  const rows = read.value
  return (
    <Block
      title="The rows"
      flush={Boolean(rows?.rows.length)}
      aside={
        <IfPage name="query">
          <Link to="/query" search={{ env, sql }}>
            See them in Query
          </Link>
        </IfPage>
      }
    >
      <Ready read={read} lines={6}>
        {({ rows: found, columns, has_more: more }) =>
          found.length ? (
            <>
              <DataTable
                label="The rows that fail"
                frameless
                rows={found}
                columns={columns.map(({ name }) => ({
                  key: name,
                  head: name,
                  kind: 'code' as const,
                  cell: (row: (typeof found)[number]) => cellText(row[name]),
                }))}
              />
              {more ? (
                <Said className="px-3 py-1.5">
                  These are the first {number(found.length)}.
                </Said>
              ) : null}
            </>
          ) : (
            <Said>No row fails now. Check it again to close this.</Said>
          )
        }
      </Ready>
    </Block>
  )
}

const LoadsOf = ({
  about,
  zone,
}: {
  about: TableAbout | null
  zone: string
}) =>
  about ? (
    <RowsByLoad table={about.table} zone={zone} now={about.observed_at} />
  ) : (
    <Said>…</Said>
  )

function BuiltFromIt({ env, table }: { env: Env; table: string }) {
  const zone = useTimeZone()
  const read = useRead(['map', env, table], () =>
    getTableMap({ data: { env, table, back: 1 } }),
  )
  const all = read.value?.depends
  return (
    <Block title="Built from it" aside={all ? number(all) : null}>
      <Ready read={read}>
        {(map) => (
          <NearLines
            label="Built from it"
            step={map.direct}
            map={map}
            env={env}
            zone={zone}
            none="Nothing is built from it yet."
          />
        )}
      </Ready>
    </Block>
  )
}

function lateFacts(
  problem: ProblemDetail,
  next: string | null,
  zone: string,
  now: string,
): Array<Fact> {
  const [table] = problem.all_tables
  const { due_at: due, updated_at: updated, ended_at: ended } = problem
  return [
    ['Table', <TableLink key="table" env={problem.env} id={table} />],
    [
      ended ? 'It was due by' : 'Should be there by',
      due ? moment(due, zone, now) : 'Not known',
    ],
    [
      ended ? 'It showed data from' : 'Shows data from',
      updated ? moment(updated, zone, now) : 'Not known',
    ],
    ended
      ? ['Loaded', moment(ended, zone, now)]
      : [
          'Next load',
          next
            ? `${moment(next, zone, now)}, on schedule`
            : 'When you start it',
        ],
  ]
}

function LatePane({ env, problem, now, ...steps }: PaneProps) {
  const zone = useTimeZone()
  const [table] = problem.all_tables
  const { page, about } = useTable(env, table)
  const [loading, setLoading] = React.useState(false)
  const { updated_at: updated, ended_at: ended } = problem
  const from = updated ? moment(updated, zone, now) : null
  return (
    <>
      <PickHeader
        mark={markOfEnd(problem, <StateMark tone="warn" />)}
        title={problem.title}
        {...steps}
        actions={
          <>
            <CreateIssue env={env} problem={problem} />
            {!ended && page?.jobs.length ? (
              <Button onClick={() => setLoading(true)}>Update now</Button>
            ) : null}
          </>
        }
      >
        {ended
          ? 'It has loaded since.'
          : `Nothing failed. ${from ? `No load has brought anything since ${from}, so it still shows the data from then.` : ''}`}
      </PickHeader>
      <FactStrip
        items={lateFacts(problem, about?.next_at ?? null, zone, now)}
      />
      <OnIt env={env} problem={problem} now={now} />
      <ToCheck
        over={Boolean(ended)}
        what={[
          ['See whether its source has something newer', 'Then update it now.'],
          [
            'It always comes later than this',
            <React.Fragment key="late">
              Change when it counts as late.{' '}
              {about ? <LateAfterOf env={env} about={about} /> : null}
            </React.Fragment>,
          ],
        ]}
      >
        <Block title={about ? rowsTitle(about.table.loads) : 'Its loads'}>
          <LoadsOf about={about} zone={zone} />
        </Block>
      </ToCheck>
      <BuiltFromIt env={env} table={table} />
      {page ? (
        <TableDialogs
          page={page}
          dialog={loading ? 'materialize' : undefined}
          onClose={() => setLoading(false)}
        />
      ) : null}
    </>
  )
}

function ReportPane({ env, problem, now, ...steps }: PaneProps) {
  const zone = useTimeZone()
  const [table] = problem.all_tables
  const { about } = useTable(env, table)
  const checks = useRead(['checks', env, table], () =>
    getAssetChecks({ data: { env, id: table } }),
  ).value
  const { busy, error, change } = useProblemChange(env, problem.id)
  const [solving, setSolving] = React.useState(false)
  const { reporter, ended_at: ended, ended_by: by } = problem
  const who = reporter ? nameOf(reporter) : 'Somebody'
  return (
    <>
      <PickHeader
        mark={markOfEnd(problem, <ReportMark />)}
        title={problem.title}
        {...steps}
        actions={
          ended ? (
            <ActionButton
              operation="v1_problem_reopen"
              variant="outline"
              disabled={Boolean(busy)}
              onClick={() => void change({ do: 'reopen' })}
            >
              It’s not solved
            </ActionButton>
          ) : (
            <>
              <CreateIssue env={env} problem={problem} />
              <ActionButton
                operation="v1_problem_solve"
                onClick={() => setSolving(true)}
              >
                It’s solved
              </ActionButton>
            </>
          )
        }
      >
        {who} reported it about {tableName(table)}
        {ended
          ? `. ${by ? nameOf(by) : 'Somebody'} solved it ${ago(ended, now)}, after ${lasting(problem.began_at, ended)}.`
          : `, ${ago(problem.began_at, now)}.`}
      </PickHeader>
      {error ? (
        <ListPad>
          <Said tone="bad">{error}</Said>
        </ListPad>
      ) : null}
      <FactStrip
        items={[
          ['Table', <TableLink key="table" env={env} id={table} />],
          [
            'Is it up to date?',
            about ? freshness(about, zone, about.observed_at).words : '…',
          ],
          [
            'Is it right?',
            checks ? rightness(checksOf(checks), zone, now).words : '…',
          ],
          ['Used, 7 days', about ? counted(about.table.uses, 'time') : '…'],
        ]}
      />
      <OnIt env={env} problem={problem} now={now} />
      <Block title={`What ${reporter ? nameInside(reporter) : 'they'} wrote`}>
        {problem.says ? (
          <p className="m-0 leading-normal whitespace-pre-wrap [overflow-wrap:anywhere]">
            {problem.says}
          </p>
        ) : (
          <Said>No more than the title.</Said>
        )}
      </Block>
      <BlockPair>
        <Block title="What changed in the week before">
          <ChangedBefore env={env} problem={problem} zone={zone} now={now} />
        </Block>
        <BuiltFromIt env={env} table={table} />
      </BlockPair>
      <Block title={about ? rowsTitle(about.table.loads) : 'Its loads'}>
        <LoadsOf about={about} zone={zone} />
      </Block>
      <SolveDialog
        env={env}
        problem={problem}
        open={solving}
        onClose={() => setSolving(false)}
      />
    </>
  )
}

const shownChanges = 6

function ChangedBefore({
  env,
  problem,
  zone,
  now,
}: Omit<PaneProps, keyof Steps> & { zone: string }) {
  const read = useRead(['problem', env, problem.id, 'changes'], () =>
    getChangesBefore({ data: { env, id: problem.id } }),
  )
  return (
    <Ready read={read}>
      {({ items }) =>
        items.length ? (
          <Facts
            keyWidth={96}
            items={items.slice(0, shownChanges).map((item) => [
              <span key="at" className="tabular-nums">
                {moment(item.at, zone, now)}
              </span>,
              <span key="what" title={item.path}>
                {item.about}
                <span className="text-muted-foreground">
                  {' '}
                  by {item.by}, in {tableName(item.path)}
                </span>
              </span>,
            ])}
          />
        ) : (
          <Said>
            phlo knows of no change to the code of this table, or of what it is
            built from.
          </Said>
        )
      }
    </Ready>
  )
}

const shownTables = 30

/** Loads that failed for a reason. While they do, the pages about failures say more. */
function LoadPane({ env, problem, now, ...steps }: PaneProps) {
  const zone = useTimeZone()
  const { all_tables: tables, ended_at: ended, reason_id: reason } = problem
  const more = tables.length - shownTables
  return (
    <>
      <PickHeader
        mark={markOfEnd(problem, <StateMark tone="bad" />)}
        title={problem.title}
        {...steps}
        actions={
          reason && !ended ? (
            <>
              <Link
                to="/runs/causes/$causeId"
                params={{ causeId: reason }}
                search={{ env }}
                className="text-[13px]"
              >
                See what to check
              </Link>
              <CreateIssue env={env} problem={problem} />
            </>
          ) : null
        }
      >
        {problem.says}
      </PickHeader>
      <FactStrip
        items={[
          ['Tables', number(tables.length)],
          ['It began', moment(problem.began_at, zone, now)],
          [
            ended ? 'It took' : 'Going on for',
            lasting(problem.began_at, ended ?? now),
          ],
        ]}
      />
      <OnIt env={env} problem={problem} now={now} />
      {tables.length ? (
        <Block
          title={ended ? 'What it held up' : 'What it holds up'}
          aside={number(tables.length)}
        >
          <Lines label="Tables">
            {tables.slice(0, shownTables).map((id) => (
              <Line key={id}>
                <TableLink env={env} id={id} />
              </Line>
            ))}
          </Lines>
          {more > 0 ? (
            <Said>
              There {are(more)} {number(more)} more.
            </Said>
          ) : null}
        </Block>
      ) : null}
    </>
  )
}

const panes = {
  check: CheckPane,
  late: LatePane,
  report: ReportPane,
  load: LoadPane,
} satisfies Record<ProblemDetail['kind'], React.ComponentType<PaneProps>>
