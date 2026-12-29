/** Works out what Home says from what the lakehouse has been doing. */
import { standingReasons } from '@/components/phlo/nav-badges'
import { standingJobs } from './reasons'
import { are, counted, listed, number } from './words'
import type { Activity, FailureReason } from './data/api/activity'

export type Problem = {
  reason: FailureReason
  /** How many tables and exported files it stops, and how many of those are files. */
  stopped: number
  files: number
  domains: FailureReason['domains']
  jobs: FailureReason['jobs']
}

/** Everyone's numbers, or those of some domains. */
export function homeView(activity: Activity, domains: Array<string> | null) {
  const mine = (domain: string) => !domains || domains.includes(domain)
  const rows = activity.tables.domains.filter((row) => mine(row.domain))
  const sum = (key: 'tables' | 'stopped' | 'late' | 'never_loaded' | 'off') =>
    rows.reduce((total, row) => total + row[key], 0)
  const total = sum('tables')
  const stopped = sum('stopped')
  const late = sum('late')
  const neverLoaded = sum('never_loaded')
  const off = sum('off')
  const problems: Array<Problem> = standingReasons(activity)
    .map((reason) => {
      const ours = reason.domains.filter((row) => mine(row.domain))
      return {
        reason,
        stopped: ours.reduce((sofar, row) => sofar + row.count, 0),
        files: ours.reduce((sofar, row) => sofar + row.files, 0),
        domains: ours,
        // No domain is known for a job that builds no table.
        jobs: domains ? [] : standingJobs(reason),
      }
    })
    .filter((problem) => problem.stopped + problem.jobs.length > 0)
    .sort((a, b) => b.stopped + b.jobs.length - (a.stopped + a.jobs.length))
  return {
    rows,
    total,
    stopped,
    late,
    neverLoaded,
    off,
    fresh: total - stopped - late - neverLoaded - off,
    problems,
  }
}
export type HomeView = ReturnType<typeof homeView>

/** `short` is what the computer is running out of, the worst first. */
export function homeTitle(
  view: HomeView,
  down: number,
  short: ReadonlyArray<{ title: string }> = [],
) {
  const { problems, stopped, total } = view
  if (problems.length) {
    const jobs = problems.reduce((sum, problem) => sum + problem.jobs.length, 0)
    const files = problems.reduce((sum, problem) => sum + problem.files, 0)
    const held = [
      stopped ? `${number(stopped)} of ${counted(total, 'table')}` : '',
      files ? counted(files, 'exported file') : '',
      jobs ? counted(jobs, 'job') : '',
    ].filter(Boolean)
    return `${counted(problems.length, 'problem')} ${are(problems.length)} holding up ${listed(held)}`
  }
  if (total && view.neverLoaded === total)
    return down
      ? `Nothing has been loaded yet, and ${counted(down, 'service')} ${are(down)} down`
      : 'Nothing has been loaded yet'
  if (down)
    return `Tables are fine, but ${counted(down, 'service')} ${are(down)} down`
  if (!total) return 'There are no tables yet'
  if (short.length) {
    const { title } = short[0]
    return `Nothing is broken, but ${title[0].toLowerCase()}${title.slice(1)}`
  }
  if (view.late)
    return `Nothing is broken, but ${counted(view.late, 'table')} ${are(view.late)} late`
  return 'Everything is working'
}

/** How the tables that are not held up are doing, in a few words for each state. */
function restWords({
  problems,
  total,
  fresh,
  late,
  neverLoaded,
  off,
}: HomeView) {
  return [
    fresh ? `${number(fresh)} ${are(fresh)} up to date` : '',
    late && problems.length ? `${number(late)} ${are(late)} late` : '',
    neverLoaded && neverLoaded < total
      ? `${number(neverLoaded)} ${are(neverLoaded, 'has', 'have')} never been loaded`
      : '',
    off ? `${number(off)} ${are(off)} turned off` : '',
  ].filter(Boolean)
}

/** The tables that are not held up, in a sentence. */
export function homeRest(view: HomeView) {
  const { problems, stopped, total, fresh, neverLoaded } = view
  if (!total) return 'Add a source, and its tables show up here.'
  const parts = restWords(view)
  const them = are(total, 'it', 'them')
  if (!parts.length)
    return neverLoaded === total ? `Run ${them} once to load ${them}.` : ''
  const joined =
    parts.length > 1
      ? `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}`
      : parts[0]
  if (fresh === total && !problems.length)
    return total === 1
      ? 'The table is up to date.'
      : `All ${number(total)} tables are up to date.`
  if (!problems.length) return `${joined}.`
  return `Of the ${stopped ? 'others' : 'tables'}, ${joined}.`
}
