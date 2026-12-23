/** Works out what Home says from what the lakehouse has been doing. */
import { standingReasons } from '@/components/phlo/nav-badges'
import { are, counted, number } from './words'
import type { Activity, FailureReason } from './data/api/activity'

export type Problem = { reason: FailureReason; stopped: number }

/** Everyone's numbers, or those of some teams. */
export function homeView(activity: Activity, teams: Array<string> | null) {
  const mine = (team: string) => !teams || teams.includes(team)
  const rows = activity.tables.teams.filter((row) => mine(row.team))
  const sum = (key: 'tables' | 'stopped' | 'late' | 'never_loaded') =>
    rows.reduce((total, row) => total + row[key], 0)
  const total = sum('tables')
  const stopped = sum('stopped')
  const late = sum('late')
  const neverLoaded = sum('never_loaded')
  const problems: Array<Problem> = standingReasons(activity)
    .map((reason) => ({
      reason,
      stopped: reason.teams
        .filter((row) => mine(row.team))
        .reduce((sofar, row) => sofar + row.count, 0),
    }))
    .filter((problem) => problem.stopped > 0)
    .sort((a, b) => b.stopped - a.stopped)
  return {
    rows,
    total,
    stopped,
    late,
    neverLoaded,
    upToDate: total - stopped - late - neverLoaded,
    problems,
  }
}
export type HomeView = ReturnType<typeof homeView>

export function homeTitle(view: HomeView, down: number) {
  const { problems, stopped, total } = view
  if (problems.length)
    return `${counted(problems.length, 'problem')} ${are(problems.length)} holding up ${number(stopped)} of ${counted(total, 'table')}`
  if (total && view.neverLoaded === total)
    return down
      ? `Nothing has been loaded yet, and ${counted(down, 'service')} ${are(down)} down`
      : 'Nothing has been loaded yet'
  if (down)
    return `Tables are fine, but ${counted(down, 'service')} ${are(down)} down`
  if (!total) return 'There are no tables yet'
  if (view.late)
    return `Nothing is broken, but ${counted(view.late, 'table')} ${are(view.late)} late`
  return 'Everything is working'
}

/** The tables that are not held up, in a sentence. */
export function homeRest(view: HomeView) {
  const { problems, total, upToDate, late, neverLoaded } = view
  if (!total) return 'Add a source, and its tables show up here.'
  const parts = [
    upToDate ? `${number(upToDate)} ${are(upToDate)} up to date` : '',
    late && problems.length ? `${number(late)} ${are(late)} late` : '',
    neverLoaded && neverLoaded < total
      ? `${number(neverLoaded)} ${are(neverLoaded, 'has', 'have')} never been loaded`
      : '',
  ].filter(Boolean)
  const them = are(total, 'it', 'them')
  if (!parts.length)
    return neverLoaded === total ? `Run ${them} once to load ${them}.` : ''
  const joined =
    parts.length > 1
      ? `${parts.slice(0, -1).join(', ')} and ${parts.at(-1)}`
      : parts[0]
  return problems.length ? `Of the others, ${joined}.` : `${joined}.`
}
