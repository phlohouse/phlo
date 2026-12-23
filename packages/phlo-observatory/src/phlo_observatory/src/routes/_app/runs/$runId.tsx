/** One run: what went wrong and what to do, how far it got, and its log across the page. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import { CheckIcon, LoaderCircleIcon, XIcon } from 'lucide-react'
import { getRunPage } from '@/lib/data/api/activity'
import { cancelRun, cancellableStatus } from '@/lib/data/api/pipelines'
import { runReportIdentity } from '@/lib/data/api/reports'
import { fixesFor } from '@/lib/fixes'
import { clock, moment, span, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { cn, formatJobLabel } from '@/lib/utils'
import { counted, number, tableName, teamName } from '@/lib/words'
import { CommandLine } from '@/components/activity/command-line'
import { PageTitle, Panel } from '@/components/activity/panel'
import { RetryRunButton } from '@/components/activity/retry'
import { StateBadge, runName } from '@/components/activity/run-list'
import { RunLog } from '@/components/activity/run-lines'
import { ActionButton } from '@/components/phlo/action-button'
import { FixRowLink } from '@/components/file-tables/fix-link'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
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
import type { RunStory } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/runs/$runId')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params, deps }) =>
    getRunPage({ data: { env: deps.env, id: params.runId } }),
  head: ({ loaderData }) => ({
    meta: [
      { title: `${loaderData ? runName(loaderData.story.run) : 'Run'} · phlo` },
    ],
  }),
  pendingComponent: PageSkeleton,
  component: RunPage,
})

type RunTable = RunStory['tables'][number]

function heading({ run, tables, reason }: RunStory) {
  const name = run.table_count > 0 ? runName(run) : formatJobLabel(run.job_id)
  const failed = tables.filter((table) => table.state === 'failed').length
  switch (run.state) {
    case 'worked':
      return `${name} loaded`
    case 'running':
      return `${name} ${run.table_count > 1 ? 'are' : 'is'} loading`
    case 'waiting':
      return `${name} ${run.table_count > 1 ? 'are' : 'is'} waiting for a turn`
    case 'cancelled':
      return `${name} ${run.table_count > 1 ? 'were' : 'was'} cancelled`
    case 'failed':
      if (run.table_count > 1 && failed)
        return `${number(failed)} of ${counted(run.table_count, 'table')} failed${reason ? `: ${reason.title}` : ''}`
      return reason ? `${name}: ${reason.title}` : `${name} did not load`
  }
}

function summary(story: RunStory, zone: string) {
  const { run } = story
  const now = run.ended_at ?? run.created_at
  const took = run.duration_seconds
  const usual = story.usual_seconds
  if (run.state === 'worked')
    return `Finished at ${clock(now, zone)}${took === null ? '' : ` after ${span(took)}`}${usual === null ? '' : `. It usually takes ${span(usual)}`}.`
  if (run.state === 'running') return runningSummary(story)
  if (run.state === 'waiting')
    return 'Other runs are ahead of it. It starts by itself.'
  if (run.state === 'cancelled')
    return `Someone stopped it at ${clock(now, zone)}.`
  return failedSummary(story)
}

function runningSummary({ run, tables, usual_seconds: usual }: RunStory) {
  const loaded = tables.filter((table) => table.state === 'worked').length
  const failed = tables.filter((table) => table.state === 'failed').length
  return [
    run.table_count > 1 && loaded + failed
      ? `${number(loaded)} of ${counted(run.table_count, 'table')} loaded so far${failed ? `, and ${number(failed)} failed` : ''}.`
      : '',
    usual === null ? '' : `It usually takes ${span(usual)}.`,
    'This page keeps itself up to date.',
  ]
    .filter(Boolean)
    .join(' ')
}

function failedSummary({ run, tables, reason }: RunStory) {
  const held = tables.filter((table) => table.state === 'held').length
  const written = tables.filter((table) => table.state === 'worked').length
  const beforeWrite =
    run.table_count === 1 &&
    tables[0]?.stages.some(
      (stage) => stage.name === 'write' && stage.state === 'not_run',
    )
  return [
    reason && reason.attempts > 1
      ? `phlo tried ${number(reason.attempts)} times.`
      : '',
    beforeWrite ? 'It stopped before writing, so the table is unchanged.' : '',
    held ? `${counted(held, 'more table')} did not get a turn.` : '',
    written ? `${counted(written, 'table')} loaded.` : '',
  ]
    .filter(Boolean)
    .join(' ')
}

function RunPage() {
  const { env, story, maintenance } = Route.useLoaderData()
  const { run } = story
  const zone = useTimeZone()
  const [full, setFull] = React.useState(false)
  const over = !['running', 'waiting'].includes(run.state)
  useRefresh(over ? 60 : 3)
  const only = run.table_count === 1 ? story.tables[0] : undefined
  const report = runReportIdentity(story.tags)
  const windows = overlappingMaintenance(
    maintenance,
    Date.parse(run.started_at ?? run.created_at),
    run.ended_at ? Date.parse(run.ended_at) : Date.now(),
  )
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title={`${runName({ ...run, job_id: formatJobLabel(run.job_id) })}, ${clock(run.started_at ?? run.created_at, zone)}`}
        meta={<StateBadge state={run.state} />}
        actions={
          <>
            {over ? null : <CancelButton env={env} story={story} />}
            {report ? (
              <Link
                to="/reports"
                search={{ env, ...report }}
                className={buttonVariants({ variant: 'outline' })}
              >
                Open the report
              </Link>
            ) : null}
            {only ? (
              <Link
                to="/assets/$assetId"
                params={{ assetId: only.asset_id }}
                search={{ env }}
                className={buttonVariants({ variant: 'outline' })}
              >
                Open the table
              </Link>
            ) : null}
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        {full ? null : (
          <div className="flex flex-col gap-4 px-4 py-5 lg:px-7 lg:py-6">
            <PageTitle title={heading(story)}>{summary(story, zone)}</PageTitle>
            {windows.map((window) => (
              <p
                key={window.id}
                className="m-0 rounded-lg bg-branch-soft px-3 py-2 text-[13px] text-branch"
              >
                This was during planned maintenance:{' '}
                {window.description ?? window.id}.
              </p>
            ))}
            {run.state === 'failed' ? <Fixes env={env} story={story} /> : null}
            <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
              {only?.stages.length ? <Stages table={only} /> : null}
              <Facts env={env} story={story} zone={zone} />
            </div>
            {story.tables.length > 1 ? (
              <RunTables env={env} tables={story.tables} />
            ) : null}
          </div>
        )}
        <RunLog
          key={`${env}:${run.run_id}`}
          env={env}
          runId={run.run_id}
          jobId={run.job_id}
          zone={zone}
          many={run.table_count > 1}
          finished={over}
          recorded={story.recorded}
          full={full}
          onFull={setFull}
        />
      </div>
    </>
  )
}

function Fixes({ env, story }: { env: Env; story: RunStory }) {
  const { reason, probably, run } = story
  const fixes = reason ? fixesFor(reason) : []
  const again = fixes.findIndex((fix) => fix.run)
  return (
    <div
      className={cn(
        'grid items-stretch gap-3.5 lg:grid-cols-2',
        fixes.length > 1 && 'xl:grid-cols-[1.2fr_1fr_1fr]',
      )}
    >
      <Panel className="flex min-w-0 flex-col gap-2.5 p-4">
        <h3 className="m-0 text-sm font-medium">What it said</h3>
        <pre className="m-0 max-h-32 overflow-auto font-mono text-[12.5px] leading-relaxed break-words whitespace-pre-wrap text-bad-text">
          {reason?.detail ?? 'The run ended without an error message.'}
        </pre>
        {reason?.file ? (
          <p className="m-0 text-[12.5px] text-muted-foreground">
            From {reason.file}
            {reason.line ? ` line ${reason.line}` : ''}
          </p>
        ) : null}
        {probably.length ? (
          <details className="text-[12.5px] text-text-2">
            <summary className="cursor-pointer">
              What else was different
            </summary>
            <ul className="mt-1 mb-0 pl-5">
              {probably.map((guess) => (
                <li key={guess}>{guess}</li>
              ))}
            </ul>
          </details>
        ) : null}
      </Panel>
      {(fixes.length
        ? fixes
        : [{ title: 'Run it again', says: 'It starts from where it failed.' }]
      ).map((fix, index) => (
        <Panel key={fix.title} className="flex min-w-0 flex-col gap-1.5 p-4">
          <h3 className="m-0 text-sm font-medium">{fix.title}</h3>
          <p className="m-0 text-[13px] leading-normal text-text-2">
            {fix.says}
          </p>
          {fix.row ? (
            <div className="mt-auto pt-2">
              <FixRowLink
                env={env}
                kind={reason?.kind}
                asset={
                  story.tables.find((table) => table.state === 'failed')
                    ?.asset_id
                }
              />
            </div>
          ) : null}
          {index === Math.max(again, 0) ? (
            <div className="mt-auto flex flex-wrap items-center gap-3 pt-2">
              <RetryRunButton env={env} runId={run.run_id} />
              {reason ? (
                <Link
                  to="/runs/causes/$causeId"
                  params={{ causeId: reason.id }}
                  search={{ env }}
                  className="text-[13px]"
                >
                  Everything this stopped
                </Link>
              ) : null}
            </div>
          ) : null}
        </Panel>
      ))}
    </div>
  )
}

const stageNames: Record<string, string> = {
  extract: 'Read the source',
  validate: 'Check the rows',
  write: 'Write the table',
}
const stageName = (name: string) =>
  stageNames[name] ?? teamName(name.replaceAll('_', ' '))
const stageSays = {
  worked: 'worked',
  failed: 'failed',
  running: 'running',
  not_run: 'not started',
}

function Stages({ table }: { table: RunTable }) {
  return (
    <ol
      aria-label="How far it got"
      className="m-0 flex list-none flex-wrap items-center gap-x-3 gap-y-2 p-0 text-[13px]"
    >
      {table.stages.map((stage, index) => (
        <li key={stage.name} className="flex items-center gap-2">
          {index ? (
            <span
              aria-hidden
              className="mr-1 hidden h-px w-6 bg-border sm:block"
            />
          ) : null}
          <span
            aria-hidden
            className={cn(
              'inline-flex size-[22px] items-center justify-center rounded-full',
              stage.state === 'worked' && 'bg-ok-soft text-ok-text',
              stage.state === 'failed' && 'bg-bad-soft text-bad-text',
              stage.state === 'running' && 'bg-info-soft text-info',
              stage.state === 'not_run' &&
                'border border-dashed border-border-strong',
            )}
          >
            {stage.state === 'worked' ? (
              <CheckIcon className="size-3" />
            ) : stage.state === 'failed' ? (
              <XIcon className="size-3" />
            ) : stage.state === 'running' ? (
              <LoaderCircleIcon className="size-3 motion-safe:animate-spin" />
            ) : null}
          </span>
          <span>{stageName(stage.name)}</span>
          <span className="sr-only">{stageSays[stage.state]}</span>
          {stage.duration_seconds === null ? null : (
            <span className="font-mono text-xs text-muted-foreground">
              {span(stage.duration_seconds)}
            </span>
          )}
        </li>
      ))}
    </ol>
  )
}

function Facts({
  env,
  story,
  zone,
}: {
  env: Env
  story: RunStory
  zone: string
}) {
  const { run } = story
  const now = run.ended_at ?? run.created_at
  const asked = run.started_at ?? run.created_at
  const facts: Array<[string, React.ReactNode]> = [
    [
      run.started_at ? 'Started' : 'Asked for',
      `${moment(asked, zone, now)}${story.launched_by ? `, by ${story.launched_by}` : ''}`,
    ],
  ]
  if (run.duration_seconds !== null)
    facts.push(['Took', span(run.duration_seconds)])
  if (run.partition) facts.push(['For', run.partition])
  if (run.state === 'failed')
    facts.push([
      'Last worked',
      story.last_worked_at
        ? moment(story.last_worked_at, zone, now)
        : 'Not lately',
    ])
  if (!run.job_id.startsWith('__'))
    facts.push([
      'Job',
      <Link
        key="job"
        to="/pipelines/$jobName"
        params={{ jobName: run.job_id }}
        search={{ env }}
      >
        {run.job_id}
      </Link>,
    ])
  return (
    <>
      <dl className="m-0 flex flex-wrap gap-x-5 gap-y-1 text-[13px] lg:ml-auto">
        {facts.map(([label, value]) => (
          <div key={label} className="flex gap-1.5">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="m-0">{value}</dd>
          </div>
        ))}
      </dl>
      <div className="w-full max-w-[420px] lg:w-auto">
        <CommandLine command={`phlo logs --run ${run.run_id.slice(0, 8)}`} />
      </div>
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
const shownTables = 10

function RunTables({ env, tables }: { env: Env; tables: Array<RunTable> }) {
  const [all, setAll] = React.useState(false)
  const shown = all ? tables : tables.slice(0, shownTables)
  return (
    <Panel aria-label="The tables in this run">
      <ul className="m-0 list-none p-0">
        {shown.map((table) => (
          <li
            key={table.asset_id}
            className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 border-t border-line-soft px-4 py-2 text-[13px] first:border-t-0 md:grid-cols-[minmax(0,1.2fr)_90px_minmax(0,1.6fr)_70px]"
          >
            <Link
              to="/assets/$assetId"
              params={{ assetId: table.asset_id }}
              search={{ env }}
              title={table.asset_id}
              className="truncate font-mono text-[12.5px]"
            >
              {tableName(table.asset_id)}
            </Link>
            <span
              className={cn(
                table.state === 'failed' && 'text-bad-text',
                table.state === 'worked' && 'text-ok-text',
                !['failed', 'worked'].includes(table.state) &&
                  'text-muted-foreground',
              )}
            >
              {tableSays[table.state]}
            </span>
            <span className="col-span-2 truncate text-muted-foreground md:col-span-1">
              {table.reason ?? ''}
            </span>
            <span className="hidden text-right text-muted-foreground tabular-nums md:inline">
              {table.duration_seconds === null
                ? ''
                : span(table.duration_seconds)}
            </span>
          </li>
        ))}
      </ul>
      {tables.length > shownTables ? (
        <button
          type="button"
          onClick={() => setAll((before) => !before)}
          className="w-full cursor-pointer border-t border-line px-4 py-2.5 text-left text-[13px] text-link"
        >
          {all ? 'Show fewer' : `Show all ${number(tables.length)}`}
        </button>
      ) : null}
    </Panel>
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
            <DialogTitle className="text-sm font-medium">
              Cancel this run?
            </DialogTitle>
          </DialogHeader>
          <DialogBody className="flex flex-col gap-2 text-[13px]">
            <p className="m-0">
              {runName(run)} stops loading. Tables that already loaded stay as
              they are, and you can run it again later.
            </p>
            {error ? (
              <p role="alert" className="m-0 text-bad-text">
                {error}
              </p>
            ) : null}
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
