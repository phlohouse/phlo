/** Does something that did not work once more, just as it was asked for. */
import { RetryRunButton } from '@/components/activity/retry'
import { Button } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { useStart } from '@/lib/use-work'
import { canRepeat, jobState } from '@/lib/work'
import type { HostJob } from '@/lib/data/api/host'
import type { WorkItem } from '@/lib/data/api/work'
import type { Env } from '@/lib/data/types'

function JobAgain({
  env,
  job,
  size,
  onStarted,
}: {
  env: Env
  job: HostJob
  size?: 'sm'
  onStarted?: (job: HostJob) => void
}) {
  const { start, busy, error } = useStart(env)
  const state = jobState(job)
  if (!canRepeat(job.kind) || (state !== 'failed' && state !== 'stopped'))
    return null
  return (
    <>
      {error ? <Said tone="bad">{error}</Said> : null}
      <Button
        size={size}
        disabled={busy}
        onClick={() =>
          void start({ kind: job.kind, details: job.details }).then(
            (started) => started && onStarted?.(started),
          )
        }
      >
        {busy ? 'Starting…' : 'Try again'}
      </Button>
    </>
  )
}

export function WorkAgain({
  env,
  item: { job, run },
  ...rest
}: {
  env: Env
  item: Pick<WorkItem, 'job' | 'run'>
  size?: 'sm'
  onStarted?: (job?: HostJob) => void
}) {
  if (job) return <JobAgain env={env} job={job} {...rest} />
  if (!run || run.backfill) return null
  if (run.state !== 'failed' && run.state !== 'cancelled') return null
  return (
    <RetryRunButton
      env={env}
      runId={run.run_id}
      status={run.state === 'failed' ? 'FAILURE' : 'CANCELED'}
      size={rest.size}
      onStarted={() => rest.onStarted?.()}
    />
  )
}
