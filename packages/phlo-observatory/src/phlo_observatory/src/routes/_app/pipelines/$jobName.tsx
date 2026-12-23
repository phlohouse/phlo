/** Defines pipeline details, run events, and guarded run operations. */
import * as React from 'react'
import {
  Link,
  createFileRoute,
  redirect,
  useRouter,
} from '@tanstack/react-router'
import { z } from 'zod'
import { Labelled } from '@/components/ui/field'
import { Heading } from '@/components/ui/heading'
import { FactGrid } from '@/components/ui/facts'
import {
  changeSchedule,
  getPipelineJob,
  launchJob,
} from '@/lib/data/api/pipelines'
import { PageHeader } from '@/components/phlo/page'
import { Mono } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
import { ActionButton } from '@/components/phlo/action-button'
import { Input } from '@/components/ui/input'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import {
  pipelineSearchSchema,
  runBadge,
  runColor,
  runDuration,
} from '@/components/pipelines/bits'
import { ConfirmedAction } from '@/components/pipelines/controls'
import {
  JobSchedules,
  scheduleActionLabel,
  scheduleConfirmation,
} from '@/components/pipelines/schedules'
import { formatRunLogTimestamp } from '@/components/pipelines/run-logs'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import { dayAndClock, span, useTimeZone } from '@/lib/time'

export const Route = createFileRoute('/_app/pipelines/$jobName')({
  validateSearch: pipelineSearchSchema.extend({
    run: z.string().min(1).optional(),
  }),
  loaderDeps: ({ search }) => ({ env: search.env, run: search.run }),
  loader: ({ params, deps }) => {
    if (deps.run)
      throw redirect({
        to: '/runs/$runId',
        params: { runId: deps.run },
        search: { env: deps.env },
        replace: true,
      })
    return getPipelineJob({ data: { id: params.jobName, env: deps.env } })
  },
  head: ({ params }) => ({ meta: [{ title: `${params.jobName} · phlo` }] }),
  component: PipelinePage,
})

type PipelineData = Awaited<ReturnType<typeof getPipelineJob>>

function JobSummary({ data }: { data: PipelineData }) {
  const { job, runs, schedules, env } = data
  const durations = runs.flatMap((run) =>
    run.duration_seconds === null ? [] : [run.duration_seconds],
  )
  const details: Array<[string, React.ReactNode]> = [
    ['Environment', env],
    ['Repository', job.repository_name],
    ['Domain', job.domain ?? 'Not declared'],
    ['Source', job.source ?? 'Not declared'],
    ['Schedules', <JobSchedules key="schedules" schedules={schedules} />],
    ['Owner', job.owners.join(' · ') || 'Not declared'],
    [
      'Average',
      durations.length
        ? runDuration(
            durations.reduce((sum, value) => sum + value, 0) / durations.length,
          )
        : 'No completed durations',
    ],
    [
      'Last run',
      runs[0] ? formatRunLogTimestamp(runs[0].created_at) : 'No run observed',
    ],
    ['Runs shown', `${runs.length} in this view`],
  ]
  return (
    <>
      <div className="flex flex-col gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <Badge
            variant={runs[0] ? runBadge(runs[0].status) : 'neutral'}
            size="lg"
            className="font-medium"
          >
            {runs[0]?.status.replace('_', ' ') ?? 'No runs'}
          </Badge>
          <span className="text-[13px] text-muted-foreground">
            {runs[0] ? 'Latest observed job status' : 'No run status available'}
          </span>
        </div>
        <Heading level={2} size="page" code>
          {job.id}
        </Heading>
        <p className="m-0 text-[13px] text-muted-foreground">
          {job.description ?? 'No description supplied.'}
        </p>
      </div>
      <FactGrid
        className="grid-cols-2 sm:grid-cols-3 xl:grid-cols-5"
        items={details.map(([label, value]) => [label, value] as const)}
      />
    </>
  )
}

function PipelinePage() {
  const data = Route.useLoaderData()
  const { job, runs, schedules, env } = data
  const navigate = Route.useNavigate()
  const router = useRouter()
  const zone = useTimeZone()
  const [partitionKey, setPartitionKey] = React.useState('')
  const [controlsOpen, setControlsOpen] = React.useState<
    'launch' | 'schedule' | null
  >(null)
  const [historyLimit, setHistoryLimit] = React.useState(50)

  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Jobs and schedules', to: '/pipelines' }]}
        title={<Mono className="text-[13.5px]">{job.id}</Mono>}
        meta={`${job.domain ?? 'Unknown domain'} · ${env}`}
        actions={
          <>
            {schedules.length ? (
              <ActionButton
                variant="outline"
                onClick={() => setControlsOpen('schedule')}
              >
                {schedules.every((schedule) => schedule.status === 'STOPPED')
                  ? 'Resume schedule'
                  : 'Pause schedule'}
              </ActionButton>
            ) : null}
            <ActionButton
              operation="v1_job_launch"
              actionContext={{ job_id: job.id }}
              variant="outline"
              onClick={() => setControlsOpen('launch')}
            >
              Launch run
            </ActionButton>
            <ActionButton
              variant="outline"
              onClick={() => void router.invalidate()}
            >
              Refresh
            </ActionButton>
          </>
        }
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
        <div className="flex min-w-0 flex-col">
          <section
            aria-label="Job"
            className="flex flex-col gap-4 border-b border-line px-4 py-5 lg:px-6"
          >
            <JobSummary data={data} />
            <Dialog
              open={controlsOpen !== null}
              onOpenChange={(open) => {
                if (!open) setControlsOpen(null)
              }}
            >
              <DialogContent className="max-w-[560px]">
                <DialogHeader>
                  <DialogTitle>
                    {controlsOpen === 'launch'
                      ? 'Launch run'
                      : 'Schedule controls'}
                  </DialogTitle>
                  <DialogDescription>
                    <Mono>{job.id}</Mono> · {env}. Each action requires
                    confirmation.
                  </DialogDescription>
                </DialogHeader>
                <DialogBody className="gap-4">
                  {controlsOpen === 'launch' ? (
                    <>
                      <Labelled label="Partition key">
                        <Input
                          value={partitionKey}
                          onChange={(event) =>
                            setPartitionKey(event.target.value)
                          }
                          placeholder="For example, 2026-08-20"
                          maxLength={256}
                        />
                        <span className="text-xs text-muted-foreground">
                          Required for partitioned jobs. Leave empty for
                          unpartitioned jobs.
                        </span>
                      </Labelled>
                      <ConfirmedAction
                        operation="v1_job_launch"
                        actionContext={{ job_id: job.id }}
                        key={`launch:${env}:${job.id}:${partitionKey.trim()}`}
                        storageKey={`phlo:launch:${env}:${job.id}:${partitionKey.trim()}`}
                        confirmation={`I confirm a new run of ${job.id} in ${env}${partitionKey.trim() ? ` for partition ${partitionKey.trim()}` : ''}.`}
                        actionLabel="Launch run"
                        acceptedMessage="The orchestrator accepted the launch. Opening the run…"
                        execute={async (idempotencyKey) => {
                          const result = await launchJob({
                            data: {
                              env,
                              job_id: job.id,
                              idempotency_key: idempotencyKey,
                              confirmed: true,
                              partition_key: partitionKey.trim() || undefined,
                            },
                          })
                          setControlsOpen(null)
                          await navigate({
                            to: '/runs/$runId',
                            params: { runId: result.run_id },
                            search: { env },
                          })
                        }}
                      />
                    </>
                  ) : null}
                  {controlsOpen === 'schedule'
                    ? schedules.map((schedule) =>
                        schedule.status === 'RUNNING' ||
                        schedule.status === 'STOPPED' ? (
                          <ConfirmedAction
                            key={`${env}:${schedule.id}:${schedule.status}`}
                            storageKey={`phlo:schedule:${env}:${schedule.id}:${schedule.status}`}
                            confirmation={scheduleConfirmation(schedule, env)}
                            actionLabel={scheduleActionLabel(schedule)}
                            acceptedMessage={`The orchestrator accepted the schedule ${schedule.status === 'RUNNING' ? 'pause' : 'resume'}.`}
                            execute={async (idempotencyKey) => {
                              await changeSchedule({
                                data: {
                                  env,
                                  schedule_id: schedule.id,
                                  action:
                                    schedule.status === 'RUNNING'
                                      ? 'pause'
                                      : 'resume',
                                  expected_status:
                                    schedule.status === 'RUNNING'
                                      ? 'RUNNING'
                                      : 'STOPPED',
                                  idempotency_key: idempotencyKey,
                                  confirmed: true,
                                },
                              })
                              await router.invalidate()
                            }}
                          />
                        ) : (
                          <ActionButton
                            key={schedule.id}
                            variant="outline"
                            disabled
                            title={`Unsupported schedule state: ${schedule.status}`}
                          >
                            Schedule control unavailable
                          </ActionButton>
                        ),
                      )
                    : null}
                </DialogBody>
              </DialogContent>
            </Dialog>
            <div className="flex flex-col gap-2.5">
              <div className="flex items-baseline gap-2">
                <Heading level={3} size="label">
                  Recent runs
                </Heading>
                <span className="text-[12.5px] text-muted-foreground">
                  oldest on the left · pick one to inspect it
                </span>
              </div>
              <div
                className="flex flex-wrap items-center gap-0.5"
                role="group"
                aria-label="Pick a run"
              >
                {[...runs]
                  .slice(0, 24)
                  .reverse()
                  .map((run) => (
                    <Link
                      key={run.run_id}
                      to="/runs/$runId"
                      params={{ runId: run.run_id }}
                      search={{ env }}
                      aria-label={`${run.status} run ${run.run_id}`}
                      title={`${run.status} · ${run.created_at}`}
                      className="group flex h-10 w-3 cursor-pointer items-center justify-center rounded-[3px] lg:h-8"
                    >
                      <span
                        className={cn(
                          'h-[22px] w-2 rounded-[2px]',
                          runColor(run.status),
                          'group-hover:opacity-75',
                        )}
                      />
                    </Link>
                  ))}
              </div>
              <div className="flex flex-wrap gap-4 text-[12.5px] text-muted-foreground">
                {[
                  ['bg-sla-ok', 'Succeeded'],
                  ['bg-bad', 'Failed'],
                  ['bg-skip-line', 'Canceled'],
                  ['bg-warn-bar', 'In progress / queued'],
                ].map(([color, label]) => (
                  <span
                    key={label}
                    className="inline-flex items-center gap-1.5"
                  >
                    <span className={cn('h-3 w-2 rounded-[2px]', color)} />
                    {label}
                  </span>
                ))}
              </div>
            </div>
          </section>
          <section
            aria-label="Run history"
            className="flex flex-col gap-3 border-b border-line px-4 py-5 lg:px-6"
          >
            <Heading level={3} size="label">
              Run history · {runs.length}
            </Heading>
            <DataTable
              label="Run history"
              rows={runs.slice(0, historyLimit)}
              rowKey={(run) => run.run_id}
              empty="It has not run yet."
              stacks
              columns={[
                {
                  key: 'when',
                  head: 'When',
                  heads: true,
                  cell: (run) => (
                    <Link
                      to="/runs/$runId"
                      params={{ runId: run.run_id }}
                      search={{ env }}
                      className={rowLinkClass}
                    >
                      {dayAndClock(run.created_at, zone)}
                    </Link>
                  ),
                },
                {
                  key: 'status',
                  head: 'Status',
                  width: '160px',
                  cell: (run) => (
                    <Badge size="sm" variant={runBadge(run.status)}>
                      {run.status}
                    </Badge>
                  ),
                },
                {
                  key: 'took',
                  head: 'Took',
                  kind: 'number',
                  width: '110px',
                  cell: (run) =>
                    run.duration_seconds === null
                      ? '–'
                      : span(run.duration_seconds),
                },
                {
                  key: 'run',
                  head: 'Run',
                  kind: 'code',
                  width: '120px',
                  title: (run) => run.run_id,
                  cell: (run) => run.run_id.slice(0, 8),
                },
              ]}
            />
            {historyLimit < runs.length ? (
              <ActionButton
                variant="outline"
                onClick={() => setHistoryLimit((limit) => limit + 50)}
              >
                Show older runs
              </ActionButton>
            ) : null}
            <Heading level={3} size="label">
              Summary · latest {data.summary.scanned_runs} runs
            </Heading>
            <p className="m-0 text-[13px] text-muted-foreground">
              {Object.entries(data.summary.counts_by_status)
                .map(([status, count]) => `${count} ${status.toLowerCase()}`)
                .join(' · ') || 'No recorded runs'}
            </p>
            <p className="m-0 text-xs text-muted-foreground">
              Duration buckets, seconds:{' '}
              {Object.entries(data.summary.duration_histogram_seconds)
                .map(([bucket, count]) => `${bucket}: ${count}`)
                .join(' · ')}
            </p>
            {data.patterns.items.map((pattern) => (
              <div key={pattern.kind} className="space-y-2 text-[13px]">
                <p className="m-0">
                  {pattern.count}{' '}
                  {pattern.kind === 'failure' ? 'failed runs' : 'slow runs'} in
                  the latest {data.patterns.scanned_runs} runs.
                </p>
                <ul className="flex flex-wrap gap-2 p-0">
                  {pattern.run_ids.map((runId) => (
                    <li key={runId} className="list-none">
                      <Link
                        to="/runs/$runId"
                        params={{ runId }}
                        search={{ env }}
                        className="font-mono text-xs underline"
                      >
                        {runId}
                      </Link>
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </section>
          <section aria-labelledby="sib-h" className="hidden flex-col lg:flex">
            <div className="flex items-baseline gap-2 px-4 pt-4 pb-2 lg:px-6">
              <Heading level={2} id="sib-h">
                {job.domain ?? 'Unknown domain'}
              </Heading>
              <span className="text-[13px] text-muted-foreground">
                {data.siblings.length} jobs in this domain
              </span>
              <Link
                to="/pipelines"
                search={(previous) => ({ ...previous, env })}
                className="ml-auto text-[13px]"
              >
                All jobs
              </Link>
            </div>
            {data.siblings.map((sibling) => (
              <Link
                key={sibling.id}
                to="/pipelines/$jobName"
                params={{ jobName: sibling.id }}
                search={{ env }}
                aria-current={sibling.id === job.id ? 'page' : undefined}
                className="min-h-10 border-b border-line-soft px-6 py-2 font-mono text-[13px]"
              >
                {sibling.id}
              </Link>
            ))}
            <DataTable
              label="Selected assets"
              className="mx-4 my-4 lg:mx-6"
              rows={job.selected_assets}
              rowKey={(key) => key.join('/')}
              empty="No selected assets or sibling-job records are available."
              columns={[
                {
                  key: 'asset',
                  head: 'Selected assets',
                  kind: 'code',
                  cell: (key) => (
                    <Link
                      to="/assets/$assetId"
                      params={{ assetId: key.join('/') }}
                      search={{ env }}
                    >
                      {key.join('/')}
                    </Link>
                  ),
                },
              ]}
            />
          </section>
        </div>
      </div>
    </>
  )
}
