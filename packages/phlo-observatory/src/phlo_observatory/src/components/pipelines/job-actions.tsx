/** Starts a job, or pauses and resumes what starts it. Each asks to be confirmed. */
import * as React from 'react'
import { Link, useNavigate, useRouter } from '@tanstack/react-router'
import { PlayIcon, PowerIcon } from 'lucide-react'
import {
  changeSchedule,
  getJobPartitions,
  launchJob,
} from '@/lib/data/api/pipelines'
import { useRead } from '@/lib/use-read'
import { TurnOffDialog, useMayTurnOff } from '@/components/assets/turned-off'
import { ActionButton } from '@/components/phlo/action-button'
import { ConfirmedAction } from '@/components/pipelines/controls'
import {
  quoted,
  scheduleActionLabel,
  scheduleConfirmation,
} from '@/components/pipelines/schedules'
import { Button, buttonVariants } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Said } from '@/components/ui/notice'
import { Labelled } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { lookAtWork } from '@/lib/use-work'
import { quotedName } from './job-name'
import { allOff } from './jobs'
import { partitionAsked, updatesWords } from './launch'
import type { getPipelineJob } from '@/lib/data/api/pipelines'

type JobPage = Awaited<ReturnType<typeof getPipelineJob>>
type Asked = 'run' | 'schedule' | 'off' | null

export function JobActions({
  page,
  alone,
}: {
  page: JobPage
  /** It has a page to itself, so there is nothing to open. */
  alone: boolean
}) {
  const [asked, setAsked] = React.useState<Asked>(null)
  const { job, schedules, env } = page
  const navigate = useNavigate()
  const off = allOff(job)
  const mayTurnOff = useMayTurnOff() && job.selected_assets.length > 0
  return (
    <>
      {alone ? null : (
        <Link
          to="/pipelines/$jobName"
          params={{ jobName: job.id }}
          search={{ env }}
          className={buttonVariants({ variant: 'outline' })}
        >
          Open
        </Link>
      )}
      {schedules.length && !off ? (
        <ActionButton variant="outline" onClick={() => setAsked('schedule')}>
          {schedules.every((schedule) => schedule.status === 'STOPPED')
            ? 'Resume schedule'
            : 'Pause schedule'}
        </ActionButton>
      ) : null}
      {mayTurnOff ? (
        <Button variant="outline" onClick={() => setAsked('off')}>
          <PowerIcon /> {off ? 'Turn on' : 'Turn off'}
        </Button>
      ) : null}
      <ActionButton
        operation="v1_job_launch"
        actionContext={{ job_id: job.id }}
        disabled={off}
        title={off ? 'All that it updates is turned off.' : undefined}
        onClick={() => setAsked('run')}
      >
        <PlayIcon /> Run
      </ActionButton>
      <TurnOffDialog
        env={env}
        what={{ job_id: job.id }}
        updates={job.selected_assets.length}
        name={job.name}
        off={off}
        open={asked === 'off'}
        onClose={() => setAsked(null)}
        // A schedule with nothing on it is no job any more, so its own page would be gone.
        onDone={() => {
          if (alone && !off)
            void navigate({ to: '/pipelines', search: { env } })
        }}
      />
      <Dialog
        open={asked === 'run' || asked === 'schedule'}
        onOpenChange={(open) => {
          if (!open) setAsked(null)
        }}
      >
        <DialogContent className="max-w-[560px]">
          <DialogHeader>
            <DialogTitle>
              {asked === 'schedule' ? 'What starts it' : 'Run this job'}
            </DialogTitle>
            <DialogDescription>
              {job.name} in {env}
            </DialogDescription>
          </DialogHeader>
          <DialogBody className="gap-4">
            {asked === 'run' ? (
              <Launch page={page} onDone={() => setAsked(null)} />
            ) : asked === 'schedule' ? (
              <Schedules page={page} />
            ) : null}
          </DialogBody>
        </DialogContent>
      </Dialog>
    </>
  )
}

function Launch({
  page: { job, env },
  onDone,
}: {
  page: JobPage
  onDone: () => void
}) {
  const navigate = useNavigate()
  const read = useRead(['job-partitions', env, job.id], () =>
    getJobPartitions({ data: { env, id: job.id } }),
  )
  const [text, setText] = React.useState('')
  const partition = text.trim()
  const asked = partitionAsked(read, partition)
  const names = job.selected_assets.map((path) => path.join('/'))
  return (
    <>
      {names.length ? (
        <Said className="wrap-anywhere">
          {updatesWords(names, job.turned_off)}
        </Said>
      ) : null}
      {asked.shown ? (
        <Labelled label={asked.label}>
          <Input
            value={text}
            onChange={(event) => setText(event.target.value)}
            placeholder={asked.example}
            aria-invalid={asked.wrong !== null}
            maxLength={256}
          />
          <span
            aria-live="polite"
            className={
              asked.wrong
                ? 'text-xs text-bad-ink'
                : 'text-xs text-muted-foreground'
            }
          >
            {asked.wrong ?? asked.help}
          </span>
        </Labelled>
      ) : null}
      <ConfirmedAction
        operation="v1_job_launch"
        actionContext={{ job_id: job.id }}
        key={`launch:${env}:${job.id}:${partition}`}
        storageKey={`phlo:launch:${env}:${job.id}:${partition}`}
        disabled={!asked.ready}
        confirmation={`I confirm a new run of ${quotedName(job.name)} in ${env}${asked.runsFor ? ` for ${asked.runsFor}` : ''}.`}
        actionLabel="Run"
        acceptedMessage="It is starting. Opening the run…"
        execute={async (idempotencyKey) => {
          const result = await launchJob({
            data: {
              env,
              job_id: job.id,
              idempotency_key: idempotencyKey,
              confirmed: true,
              partition_key: asked.shown && partition ? partition : undefined,
            },
          })
          onDone()
          lookAtWork()
          await navigate({
            to: '/runs/$runId',
            params: { runId: result.run_id },
            search: { env },
          })
        }}
      />
    </>
  )
}

function Schedules({ page: { schedules, env } }: { page: JobPage }) {
  const router = useRouter()
  return schedules.map((schedule) => {
    const { id, status } = schedule
    if (status !== 'RUNNING' && status !== 'STOPPED')
      return (
        <ActionButton
          key={id}
          variant="outline"
          disabled
          title={`phlo does not know the state ${status}`}
        >
          {quoted(id)} can’t be changed here
        </ActionButton>
      )
    const pauses = status === 'RUNNING'
    return (
      <ConfirmedAction
        key={`${env}:${id}:${status}`}
        storageKey={`phlo:schedule:${env}:${id}:${status}`}
        confirmation={scheduleConfirmation(schedule, env)}
        actionLabel={scheduleActionLabel(schedule)}
        acceptedMessage={
          pauses ? 'It is paused.' : 'It starts by itself again.'
        }
        execute={async (idempotencyKey) => {
          await changeSchedule({
            data: {
              env,
              schedule_id: id,
              action: pauses ? 'pause' : 'resume',
              expected_status: status,
              idempotency_key: idempotencyKey,
              confirmed: true,
            },
          })
          await router.invalidate()
        }}
      />
    )
  })
}
