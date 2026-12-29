/** In the pane of a service or a tool: what goes on with it now, step by step. */
import { Link } from '@tanstack/react-router'
import { StepMark } from '@/components/work/steps'
import { ProgressBar } from '@/components/ui/marks'
import { useWork } from '@/lib/use-work'
import { jobAbout, jobPath, jobWords } from '@/lib/work'
import type { HostJob } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

/** What the lakehouse's computer does now that is about this, if anything. */
export function useJobAbout(
  env: Env,
  isAbout: (job: HostJob) => boolean,
): { job: HostJob; now: string } | null {
  const work = useWork(env)
  const job = work?.items.find(
    (item) => !item.over && item.job && isAbout(item.job),
  )?.job
  return work && job ? { job, now: work.observed_at } : null
}

export function JobStrip({
  env,
  job,
  now,
}: {
  env: Env
  job: HostJob
  now: string
}) {
  const { going } = job
  const steps = going?.steps ?? []
  return (
    <section
      aria-label={jobWords(job).doing}
      className="shrink-0 border-b border-line bg-primary-soft px-3 py-2 text-[13px]"
    >
      <div className="flex min-w-0 items-center gap-2">
        <StepMark state="running" />
        <span className="shrink-0 font-medium">{jobWords(job).doing}</span>
        <span className="min-w-0 flex-1 truncate text-text-3 tabular-nums">
          {jobAbout(job, now)}
        </span>
        <Link to={jobPath(job)} search={{ env }} className="shrink-0">
          Open its page
        </Link>
      </div>
      {typeof going?.share === 'number' ? (
        <div className="mt-2">
          <ProgressBar label="How far it is" share={going.share} bad={0} />
        </div>
      ) : null}
      {steps.length > 1 ? (
        <ol
          aria-label="Steps"
          className="m-0 mt-2 flex list-none flex-wrap gap-x-5 gap-y-1 p-0 text-[12.5px]"
        >
          {steps.map(({ name, state }, at) => (
            <li key={at} className="flex items-center gap-1.5">
              <StepMark state={state} />
              <span className={state === 'running' ? 'font-medium' : ''}>
                {name}
              </span>
            </li>
          ))}
        </ol>
      ) : null}
    </section>
  )
}
