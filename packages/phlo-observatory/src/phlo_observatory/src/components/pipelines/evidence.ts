/** Finds observed overlap, without claiming a shared root cause. */
import { NOT_SAID } from './bits'
import { newestFirst, stateOf } from './jobs'
import type { ApiRun, getPipelineList } from '@/lib/data/api/pipelines'
import type { PipelineSearch, jobStates } from './bits'
import type { JobRow } from './jobs'

type PipelineData = Awaited<ReturnType<typeof getPipelineList>>
type Job = PipelineData['jobs'][number]
type Identity = { subject: string; email: string | null }

/** How the last run of a job went. */
export function lastState(latest?: ApiRun): (typeof jobStates)[number] {
  if (!latest) return 'never'
  const state = stateOf(latest)
  return state === 'failed' || state === 'worked' ? state : 'other'
}

function ownsJob(job: Job, identity: Identity) {
  return job.owners.some(
    (owner) => owner === identity.email || owner === identity.subject,
  )
}

/** The runs by a key, each in the order they came. */
export function groupedBy<TKey>(
  runs: Array<ApiRun>,
  keyOf: (run: ApiRun) => TKey,
) {
  const groups = new Map<TKey, Array<ApiRun>>()
  for (const run of runs) {
    const group = groups.get(keyOf(run))
    if (group) group.push(run)
    else groups.set(keyOf(run), [run])
  }
  return groups
}

/** Every job with its runs. Those that failed last time come first. */
export function jobRows(jobs: Array<Job>, runs: Array<ApiRun>): Array<JobRow> {
  const byJob = groupedBy(newestFirst(runs), (run) => run.job_id)
  const failed = ({ runs: [latest] }: JobRow) =>
    lastState(latest) === 'failed' ? 0 : 1
  return jobs
    .map((job) => ({ job, runs: byJob.get(job.id) ?? [] }))
    .sort(
      (a, b) =>
        failed(a) - failed(b) || a.job.name.localeCompare(b.job.name, 'en'),
    )
}

export function countStates(rows: Array<JobRow>) {
  const counts = { failed: 0, worked: 0, other: 0, never: 0 }
  for (const { runs } of rows) counts[lastState(runs[0])] += 1
  return counts
}

export function pipelineMatches(
  { job, runs }: JobRow,
  { q = '', last, domain, owner, source, saved }: PipelineSearch,
  identity: Identity,
) {
  const named = (chosen: string | undefined, names: Array<string>) =>
    !chosen || (chosen === NOT_SAID ? !names.length : names.includes(chosen))
  return (
    [job.name, job.id].some((words) =>
      words.toLowerCase().includes(q.trim().toLowerCase()),
    ) &&
    (!last || lastState(runs[0]) === last) &&
    named(domain, job.domains) &&
    named(owner, job.owners) &&
    named(source, job.source ? [job.source] : []) &&
    (saved !== 'mine' || ownsJob(job, identity)) &&
    (saved !== 'release' || job.feeds_batch_release)
  )
}

export function overlappingMaintenance(
  windows: PipelineData['maintenance']['items'],
  start: number,
  end: number,
) {
  return windows.filter(
    (window) =>
      Date.parse(window.starts_at) < end && Date.parse(window.ends_at) > start,
  )
}

export function correlatedFailures(
  jobs: PipelineData['jobs'],
  runs: Array<ApiRun>,
) {
  const failed = runs
    .filter((run) => run.status === 'FAILURE')
    .sort((a, b) => Date.parse(a.created_at) - Date.parse(b.created_at))
  const groups: Array<{ source: string; runs: Array<ApiRun> }> = []
  for (const run of failed) {
    const source = jobs.find((job) => job.id === run.job_id)?.source
    if (!source) continue
    const group = groups.findLast(
      (item) =>
        item.source === source &&
        Date.parse(run.created_at) - Date.parse(item.runs[0].created_at) <=
          10 * 60 * 1000,
    )
    if (group) group.runs.push(run)
    else groups.push({ source, runs: [run] })
  }
  return groups.filter(
    (group) => new Set(group.runs.map((run) => run.job_id)).size > 1,
  )
}
