/** One run: how far it got, why it stopped, and what that means for its tables. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import {
  ExplainButton,
  Explained,
  useExplain,
} from '@/components/ask/explained'
import { getActivityRuns, getReason, getRunPage } from '@/lib/data/api/activity'
import { cancelRun, cancellableStatus } from '@/lib/data/api/pipelines'
import { runReportIdentity } from '@/lib/data/api/run-report'
import { getTableAbout } from '@/lib/data/api/tables'
import { partsWords } from '@/lib/backfills'
import { fixesFor } from '@/lib/fixes'
import { loadsWords } from '@/lib/marks'
import { moment, span, useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { describeCron } from '@/lib/notebook'
import { JobName, useJobName } from '@/components/pipelines/job-name'
import {
  are,
  counted,
  listed,
  number,
  sentence,
  tableName,
  tablesAndFiles,
  teamName,
} from '@/lib/words'
import { CommandLine } from '@/components/activity/command-line'
import { FewLines } from '@/components/activity/few-lines'
import { HeldTables } from '@/components/activity/held-tables'
import { RetryRunButton } from '@/components/activity/retry'
import {
  RunName,
  runName,
  stateLabel,
  stateMark,
} from '@/components/activity/run-list'
import { RunLink } from '@/components/activity/run-link'
import { LoadMarks } from '@/components/assets/parts'
import { FixRowLink } from '@/components/file-tables/fix-link'
import { ActionButton } from '@/components/phlo/action-button'
import { overlappingMaintenance } from '@/components/pipelines/evidence'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { SpanBars, StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import type { Steps } from '@/components/activity/cause'
import type { Fact } from '@/components/ui/facts'
import type { SpanBar } from '@/components/ui/marks'
import type { RunStory } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'
import type { NameOfJob } from '@/components/pipelines/job-name'

type RunTable = RunStory['tables'][number]
type RunPage = Awaited<ReturnType<typeof getRunPage>>
type RunTab = 'overview' | 'tables' | 'earlier' | 'settings'

/** Reads a run, for the pane beside a list. */
export function RunPane({
  env,
  id,
  ...steps
}: Steps & { env: Env; id: string }) {
  const read = useRead(['run', env, id], () =>
    getRunPage({ data: { env, id } }),
  )
  return read.value ? (
    <RunView page={read.value} {...steps} />
  ) : (
    <ListPad>
      <BackToList onBack={steps.onBack} />
      <Ready read={read} lines={8}>
        {() => null}
      </Ready>
    </ListPad>
  )
}

const isOver = ({ state }: RunStory['run']) =>
  state !== 'running' && state !== 'waiting'

/** A table that is the only one of its run says more about the run than the run does. */
const onlyTable = ({ run, tables }: RunStory) =>
  run.table_count === 1 ? tables[0] : undefined

/** Nothing that it was for is left, so running it again can't work. */
const allGone = ({ tables }: RunStory) =>
  tables.length > 0 && tables.every((table) => !table.in_project)

export const runTitle = ({ run }: RunStory, nameOf?: NameOfJob) =>
  runName(run, nameOf)

export function RunView({
  page: { env, story, maintenance, observed_at: now },
  alone = false,
  ...steps
}: Steps & {
  page: RunPage
  /** It has a page to itself, with all of its log below. */
  alone?: boolean
}) {
  const { run } = story
  const zone = useTimeZone()
  const [tab, setTab] = React.useState<RunTab>('overview')
  const only = onlyTable(story)
  const windows = overlappingMaintenance(
    maintenance,
    Date.parse(run.started_at ?? run.created_at),
    run.ended_at ? Date.parse(run.ended_at) : Date.now(),
  )
  // A job of its own, or one table, has runs to compare with.
  const same =
    only?.asset_id ?? (run.job_id.startsWith('__') ? null : run.job_id)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={stateMark[run.state]} />}
        title={runTitle(story, useJobName())}
        code={run.table_count > 0}
        {...steps}
        actions={<RunActions env={env} story={story} alone={alone} />}
      >
        {happened(story, zone, now)}
      </PickHeader>
      {windows.map((window) => (
        <Notice key={window.id} strip>
          This was during planned maintenance: {window.description ?? window.id}
          .
        </Notice>
      ))}
      <FactStrip items={topFacts(story, zone, now)} />
      <Tabs
        value={tab}
        onValueChange={(next: RunTab) => setTab(next)}
        className="shrink-0"
      >
        <TabsList aria-label="Parts of this run">
          <TabsTrigger value="overview">What happened</TabsTrigger>
          {story.tables.length > 1 ? (
            <TabsTrigger value="tables">
              {tablesAndFiles(story.tables.length, run.file_count)}
            </TabsTrigger>
          ) : null}
          {same ? <TabsTrigger value="earlier">Other runs</TabsTrigger> : null}
          <TabsTrigger value="settings">Settings</TabsTrigger>
        </TabsList>
        <TabsContent value="overview" className="flex flex-col">
          <Happened env={env} story={story} zone={zone} alone={alone} />
        </TabsContent>
        <TabsContent value="tables">
          <RunTables env={env} tables={story.tables} />
        </TabsContent>
        {same ? (
          <TabsContent value="earlier">
            <OtherRuns env={env} of={same} zone={zone} current={run.run_id} />
          </TabsContent>
        ) : null}
        <TabsContent value="settings">
          <Settings env={env} story={story} />
        </TabsContent>
      </Tabs>
    </>
  )
}

function RunActions({
  env,
  story,
  alone,
}: {
  env: Env
  story: RunStory
  alone: boolean
}) {
  const { run } = story
  const only = onlyTable(story)
  const report = runReportIdentity(story.tags)
  const quiet = buttonVariants({ variant: 'outline' })
  return (
    <>
      {isOver(run) || story.part_of?.ends_together ? null : (
        <CancelButton env={env} story={story} />
      )}
      {story.part_of ? (
        <Link
          to="/runs/loads/$loadId"
          params={{ loadId: story.part_of.backfill_id }}
          search={{ env }}
          className={quiet}
        >
          Open the whole load
        </Link>
      ) : null}
      {report ? (
        <Link to="/runs/report" search={{ env, ...report }} className={quiet}>
          Open the report
        </Link>
      ) : null}
      {only?.in_project && alone ? (
        <Link
          to="/assets/$assetId"
          params={{ assetId: only.asset_id }}
          search={{ env }}
          className={quiet}
        >
          Open the {only.kind}
        </Link>
      ) : null}
      {alone ? null : (
        <Link
          to="/runs/$runId"
          params={{ runId: run.run_id }}
          search={{ env }}
          className={quiet}
        >
          Open
        </Link>
      )}
      {(run.state === 'failed' || run.state === 'cancelled') &&
      !allGone(story) ? (
        <RetryRunButton
          env={env}
          runId={run.run_id}
          status={run.state === 'failed' ? 'FAILURE' : 'CANCELED'}
        />
      ) : null}
    </>
  )
}

/** What happened, in a sentence or two. */
function happened(story: RunStory, zone: string, now: string) {
  const { run, reason } = story
  if (run.state !== 'failed') return summary(story, zone, now)
  const at = whenWords(run.ended_at ?? run.created_at, zone, now)
  return `Failed ${at}${reason ? `. ${sentence(reason.title)}` : ''}. ${failedSummary(story)}`
}

function summary(story: RunStory, zone: string, now: string) {
  const { run } = story
  const ended = whenWords(run.ended_at ?? run.created_at, zone, now)
  const took = run.duration_seconds
  const usual = story.usual_seconds
  if (run.state === 'worked')
    return `Finished ${ended}${took === null ? '' : ` after ${span(took)}`}${usual === null ? '' : `. It usually takes ${span(usual)}`}.`
  if (run.state === 'running') return runningSummary(story)
  if (run.state === 'waiting')
    return story.part_of
      ? 'It is part of a load of many days, and waits for its turn. It starts by itself.'
      : 'Other runs are ahead of it. It starts by itself.'
  if (run.state === 'cancelled') return `Someone stopped it ${ended}.`
  return failedSummary(story)
}

function runningSummary({
  run,
  status,
  tables,
  usual_seconds: usual,
}: RunStory) {
  if (status === 'CANCELING')
    return 'It is being stopped. What is loading now may finish first.'
  const loaded = tables.filter((table) => table.state === 'worked').length
  const failed = tables.filter((table) => table.state === 'failed').length
  return [
    run.table_count > 1 && loaded + failed
      ? `${number(loaded)} of ${tablesAndFiles(run.table_count, run.file_count)} done so far${failed ? `, and ${number(failed)} failed` : ''}.`
      : '',
    usual === null ? '' : `It usually takes ${span(usual)}.`,
    'This page keeps itself up to date.',
  ]
    .filter(Boolean)
    .join(' ')
}

function failedSummary({ run, tables, reason }: RunStory) {
  const inState = (state: RunTable['state']) => {
    const those = tables.filter((table) => table.state === state)
    const files = those.filter((table) => table.kind === 'file').length
    return those.length ? tablesAndFiles(those.length, files) : ''
  }
  const held = inState('held')
  const written = inState('worked')
  const beforeWrite =
    run.table_count === 1 &&
    tables[0]?.stages.some(
      (stage) => stage.name === 'write' && stage.state === 'not_run',
    )
  return [
    reason && reason.attempts > 1
      ? `phlo tried ${number(reason.attempts)} times.`
      : '',
    beforeWrite
      ? `It stopped before writing, so the ${tables[0]?.kind ?? 'table'} is unchanged.`
      : '',
    held ? `${held} did not get a turn.` : '',
    written ? `${written} worked.` : '',
  ]
    .filter(Boolean)
    .join(' ')
}

// A schedule that phlo made is called by its cron expression.
export function askedBy(by: string | null): string {
  if (!by) return ''
  const cron = /^schedule (.+)$/.exec(by)?.[1]
  return cron ? `, by the schedule “${describeCron(cron)}”` : `, by ${by}`
}

function topFacts(story: RunStory, zone: string, now: string): Array<Fact> {
  const { run } = story
  const usual = story.usual_seconds
  return [
    [
      'Asked for',
      `${moment(run.created_at, zone, now)}${askedBy(story.launched_by)}`,
    ],
    [
      'Took',
      run.duration_seconds === null
        ? isOver(run)
          ? 'Not known'
          : 'Not over yet'
        : `${span(run.duration_seconds)}${usual === null ? '' : `, usually ${span(usual)}`}`,
    ],
    ['Team', run.teams.length ? listed(run.teams.map(teamName)) : 'None'],
    [
      'Run',
      <span key="run" className="font-mono text-[12.5px]" title={run.run_id}>
        {run.run_id.slice(0, 8)}
      </span>,
    ],
  ]
}

function Happened({
  env,
  story,
  zone,
  alone,
}: {
  env: Env
  story: RunStory
  zone: string
  alone: boolean
}) {
  const { run, reason } = story
  const only = onlyTable(story)
  const explaining = useExplain(run.run_id)
  const steps = only?.stages.length ? (
    <Block title="Steps">
      <SpanBars label="How far it got" bars={stepBars(only)} />
    </Block>
  ) : null
  const fixes =
    run.state === 'failed' ? (
      <Block title="What to check">
        <Fixes env={env} story={story} />
        <ExplainButton {...explaining} />
      </Block>
    ) : null
  return (
    <>
      {steps && fixes ? (
        <BlockPair>
          {steps}
          {fixes}
        </BlockPair>
      ) : (
        (steps ?? fixes)
      )}
      {fixes ? <Explained run={run.run_id} explaining={explaining} /> : null}
      {alone ? null : (
        <FewLines
          env={env}
          runId={run.run_id}
          table={
            story.tables.find(
              (table) =>
                table.state === 'failed' && table.reason === reason?.title,
            )?.asset_id
          }
          title="Log"
          zone={zone}
          otherwise={
            reason?.detail ??
            (isOver(run)
              ? 'phlo kept no lines of this run.'
              : 'Nothing has been written yet.')
          }
        />
      )}
      <Around env={env} table={only} reasonId={reason?.id} zone={zone} />
    </>
  )
}

const stageNames: Record<string, string> = {
  extract: 'Read the source',
  validate: 'Check the rows',
  write: 'Write the table',
}
const stageName = (name: string) =>
  stageNames[name] ?? teamName(name.replaceAll('_', ' '))

/** Each step where it ran within the whole, as they follow each other. */
function stepBars({ stages }: RunTable): Array<SpanBar> {
  const whole = Math.max(
    1e-9,
    stages.reduce((sum, stage) => sum + (stage.duration_seconds ?? 0), 0),
  )
  let sofar = 0
  return stages.map(({ name, state, duration_seconds: took }) => {
    const from = sofar / whole
    sofar += took ?? 0
    return {
      name: stageName(name),
      from: state === 'not_run' ? null : from,
      length: (took ?? 0) / whole,
      bad: state === 'failed',
      took:
        state === 'not_run'
          ? 'Did not run'
          : state === 'running'
            ? 'Running'
            : took === null
              ? sentence(state)
              : span(took),
    }
  })
}

function Fixes({ env, story }: { env: Env; story: RunStory }) {
  const { reason, probably } = story
  const fixes = allGone(story)
    ? [
        {
          title: 'Nothing',
          says: 'What this run was for is no longer in the project.',
        },
      ]
    : reason
      ? fixesFor(reason)
      : [{ title: 'Run it again', says: 'It starts from where it failed.' }]
  return (
    <>
      <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
        {fixes.map((fix) => (
          <li key={fix.title}>
            <span className="font-medium">{fix.title}.</span> {fix.says}
            {'row' in fix && fix.row ? (
              <div className="pt-1.5">
                <FixRowLink
                  env={env}
                  kind={reason?.kind}
                  asset={
                    story.tables.find(
                      (table) => table.state === 'failed' && table.in_project,
                    )?.asset_id
                  }
                />
              </div>
            ) : null}
          </li>
        ))}
      </ul>
      {probably.length ? (
        <Fold title="What else was different" className="mt-1.5">
          <ul className="m-0 pl-5 wrap-anywhere text-text-3">
            {probably.map((guess) => (
              <li key={guess}>{guess}</li>
            ))}
          </ul>
        </Fold>
      ) : null}
    </>
  )
}

/** How its table has been doing, and what else stopped for the same reason. */
function Around({
  env,
  table,
  reasonId,
  zone,
}: {
  env: Env
  table?: RunTable
  reasonId?: string
  zone: string
}) {
  const about = useRead(
    ['about', env, table?.asset_id],
    () => getTableAbout({ data: { env, table: table?.asset_id ?? '' } }),
    table?.in_project === true,
  )
  const reason = useRead(
    ['reason', env, '7d', reasonId],
    () => getReason({ data: { env, id: reasonId ?? '', range: '7d' } }),
    reasonId !== undefined,
  )
  const past = table?.in_project ? (
    <Block title={`${tableName(table.asset_id)}, the last 24 times`}>
      <Ready read={about} lines={2}>
        {({ table: listing, observed_at: now, next_at: next }) => (
          <div className="flex flex-col gap-1.5 pt-1">
            <LoadMarks table={listing} zone={zone} now={now} />
            <Said>
              {loadsWords(listing.loads, zone, now, listing.kind)}
              {next ? ` The next one is at ${moment(next, zone, now)}.` : ''}
            </Said>
          </div>
        )}
      </Ready>
    </Block>
  ) : null
  const elsewhere =
    reasonId === undefined || reason.error ? null : (
      <Block
        title="Same reason elsewhere"
        aside={
          <Link
            to="/runs/causes/$causeId"
            params={{ causeId: reasonId }}
            search={{ env }}
          >
            {reason.value
              ? counted(reason.value.run_count, 'run')
              : 'Everything it stopped'}
          </Link>
        }
      >
        <Ready read={reason} lines={2}>
          {({ teams }) =>
            teams.length ? (
              <Lines label="What stopped, by team">
                {teams.slice(0, 5).map(({ team, count, files }) => (
                  <Line key={team} aside={tablesAndFiles(count, files)}>
                    {teamName(team)}
                  </Line>
                ))}
              </Lines>
            ) : (
              <Said>Nothing else is waiting for it.</Said>
            )
          }
        </Ready>
      </Block>
    )
  const held = reason.value?.tables ?? []
  return (
    <>
      {past && elsewhere ? (
        <BlockPair>
          {past}
          {elsewhere}
        </BlockPair>
      ) : (
        (past ?? elsewhere)
      )}
      {reason.value && held.length > 1 ? (
        <Block title="What it holds up" flush>
          <HeldTables
            env={env}
            tables={held}
            first={5}
            zone={zone}
            now={reason.value.observed_at}
          />
        </Block>
      ) : null}
    </>
  )
}

/** The latest runs of the same table or job. */
function OtherRuns({
  env,
  of,
  zone,
  current,
}: {
  env: Env
  of: string
  zone: string
  current: string
}) {
  const read = useRead(['runs-of', env, of], () =>
    getActivityRuns({ data: { env, range: '30d', subject: of } }),
  )
  const runs = read.value?.items ?? []
  const now = new Date().toISOString()
  return read.value ? (
    <Lines label={`Runs of ${of}`} lined>
      {runs.map((run) => (
        <Line
          key={run.run_id}
          mark={<StateMark tone={stateMark[run.state]} />}
          aside={
            run.duration_seconds === null ? null : span(run.duration_seconds)
          }
        >
          {run.run_id === current && !run.backfill ? (
            <span className="font-medium">
              {moment(run.created_at, zone, now)}, this one
            </span>
          ) : (
            <RunLink env={env} run={run}>
              {moment(run.created_at, zone, now)}
            </RunLink>
          )}{' '}
          <span className="text-text-3">
            {run.backfill ? `${partsWords(run.backfill)}. ` : ''}
            {run.reason ?? stateLabel[run.state]}
          </span>
        </Line>
      ))}
    </Lines>
  ) : (
    <ListPad>
      <Ready read={read} lines={6}>
        {() => null}
      </Ready>
    </ListPad>
  )
}

/** What it was started with. */
function Settings({ env, story }: { env: Env; story: RunStory }) {
  const { run } = story
  const items: Array<Fact> = []
  if (!run.job_id.startsWith('__'))
    items.push([
      'Job',
      <Link
        key="job"
        to="/pipelines/$jobName"
        params={{ jobName: run.job_id }}
        search={{ env }}
      >
        <JobName id={run.job_id} />
      </Link>,
    ])
  if (run.partition) items.push(['For', run.partition])
  items.push([
    'Run',
    <span key="run" className="font-mono text-[12.5px]">
      {run.run_id}
    </span>,
  ])
  const tags = Object.entries(story.tags).toSorted(([a], [b]) =>
    a.localeCompare(b),
  )
  return (
    <>
      <Block title="Started with">
        <Facts keyWidth={96} items={items} />
      </Block>
      {tags.length ? (
        <Block title="Tags">
          <Facts
            keyWidth={190}
            className="font-mono text-[12px]"
            items={tags}
          />
        </Block>
      ) : null}
      <Block title="From the terminal">
        <CommandLine command={`phlo logs --run ${run.run_id.slice(0, 8)}`} />
      </Block>
    </>
  )
}

const tableSays: Record<RunTable['state'], string> = {
  worked: 'Loaded',
  failed: 'Failed',
  held: 'No turn',
  running: 'Loading',
  waiting: 'Waiting',
  cancelled: 'Cancelled',
}
const fileSays: typeof tableSays = {
  ...tableSays,
  worked: 'Written',
  running: 'Being written',
}
const shownTables = 50

function RunTables({ env, tables }: { env: Env; tables: Array<RunTable> }) {
  const [all, setAll] = React.useState(false)
  const shown = all ? tables : tables.slice(0, shownTables)
  return (
    <DataTable
      label="What this run updates"
      frameless
      stacks
      rows={shown}
      rowKey={(table) => table.asset_id}
      columns={[
        {
          key: 'table',
          head: 'What it updates',
          kind: 'code',
          className: '@max-two/page:flex-1',
          title: (table) => table.asset_id,
          cell: (table) =>
            table.in_project ? (
              <Link
                to="/assets/$assetId"
                params={{ assetId: table.asset_id }}
                search={{ env }}
              >
                {tableName(table.asset_id)}
              </Link>
            ) : (
              <span title="It is no longer in the project">
                {tableName(table.asset_id)}
              </span>
            ),
        },
        {
          key: 'state',
          head: 'Result',
          width: '100px',
          className: (table) =>
            table.state === 'failed'
              ? 'text-bad-text'
              : table.state === 'worked'
                ? 'text-ok-text'
                : 'text-muted-foreground',
          cell: (table) =>
            (table.kind === 'file' ? fileSays : tableSays)[table.state],
        },
        {
          key: 'why',
          head: 'Why',
          phone: 'line',
          className: 'text-muted-foreground',
          title: (table) => table.reason ?? undefined,
          cell: (table) => table.reason ?? '',
        },
        {
          key: 'took',
          head: 'Took',
          width: '90px',
          kind: 'number',
          phone: 'hide',
          className: 'text-muted-foreground',
          cell: (table) =>
            table.duration_seconds === null ? '' : span(table.duration_seconds),
        },
      ]}
      footer={
        tables.length > shownTables ? (
          <Button variant="link" onClick={() => setAll((before) => !before)}>
            {all ? 'Show fewer' : `Show all ${number(tables.length)}`}
          </Button>
        ) : null
      }
    />
  )
}

function CancelButton({ env, story }: { env: Env; story: RunStory }) {
  const router = useRouter()
  const [open, setOpen] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const { run } = story
  const status = cancellableStatus(story.status)
  if (!status) return null
  async function cancel(expected: NonNullable<typeof status>) {
    setBusy(true)
    setError(undefined)
    try {
      await cancelRun({
        data: {
          env,
          run_id: run.run_id,
          expected_status: expected,
          idempotency_key: crypto.randomUUID(),
          confirmed: true,
        },
      })
      setOpen(false)
      await router.invalidate()
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'It could not be cancelled.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <ActionButton
        operation="v1_run_cancel"
        actionContext={{ run_id: run.run_id }}
        variant="outline"
        onClick={() => setOpen(true)}
      >
        Cancel the run
      </ActionButton>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[440px]">
          <DialogHeader>
            <DialogTitle className="text-[13px] font-medium">
              Cancel this run?
            </DialogTitle>
          </DialogHeader>
          <DialogBody className="flex flex-col gap-2 text-[13px]">
            <p className="m-0">
              <RunName run={run} />{' '}
              {are(Math.max(1, run.table_count), 'stops', 'stop')}. What is
              already written stays as it is, and you can run it again later.
            </p>
            {error ? <Said tone="bad">{error}</Said> : null}
          </DialogBody>
          <DialogFooter>
            <Button variant="outline" onClick={() => setOpen(false)}>
              Keep it running
            </Button>
            <Button
              variant="destructive"
              disabled={busy}
              onClick={() => void cancel(status)}
            >
              {busy ? 'Cancelling…' : 'Cancel the run'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
