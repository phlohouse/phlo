/** Says in words why loads failed. */
import { missingWords, standingJobs } from '@/lib/reasons'
import { formatJobLabel } from '@/lib/utils'
import { quotedName } from '@/components/pipelines/job-name'
import {
  are,
  counted,
  listed,
  tableName,
  tablesAndFiles,
  teamName,
} from '@/lib/words'
import type { FailureReason } from '@/lib/data/api/activity'
import type { NameOfJob } from '@/components/pipelines/job-name'

/** How many exported files a reason stops. */
export const filesIn = ({ teams }: Pick<FailureReason, 'teams'>) =>
  teams.reduce((sum, { files }) => sum + files, 0)

/** "38 tables in 3 teams", or the names when there are few. */
export function stoppedTables(
  reason: FailureReason,
  stopped: number,
  files = filesIn(reason),
  /** Whose tables to count. */
  teams = reason.teams,
) {
  const names = teams.flatMap((team) => team.names).toSorted()
  if (stopped <= 3 && names.length >= stopped)
    return listed(names.slice(0, stopped).map(tableName))
  const where =
    teams.length > 1
      ? ` in ${counted(teams.length, 'team')}`
      : teams[0]
        ? ` in ${teamName(teams[0].team)}`
        : ''
  return `${tablesAndFiles(stopped, files)}${where}`
}

const why: Record<FailureReason['kind'], string> = {
  unreachable: 'could not be loaded without it.',
  refused: 'could not be loaded: it did not accept the sign-in.',
  stopped: 'stopped part way because the process loading them was ended.',
  table: 'read from that table and stopped without it.',
  column: 'need that column and stopped without it.',
  new_column:
    'stopped before saving, because that column is not in the schema.',
  file: 'read from that file and stopped without it.',
  check: 'did not pass a check, so nothing was written.',
  row: 'stopped before saving, because of a row in a file.',
  code: 'stopped on an error in the code.',
  error: 'stopped with this error.',
}

/** What someone opening the stopped tables sees, without a full stop. */
export function stillShown(
  reason: FailureReason,
  stopped = reason.stopped_count,
) {
  const never = reason.never_loaded_count
  if (stopped && filesIn(reason) >= reason.stopped_count)
    return never >= reason.stopped_count
      ? `${stopped === 1 ? 'It has' : 'They have'} never been written`
      : 'What was written before stays as it is'
  if (never >= reason.stopped_count)
    return stopped === 1 ? 'It has never loaded' : 'They have never loaded'
  if (never && stopped > 1)
    return 'Those that loaded before still show what they last loaded'
  return stopped === 1
    ? 'It still shows what it last loaded'
    : 'They still show what they last loaded'
}

/** "The job export", or "3 jobs" with the names of a few. */
export function namedJobs(
  jobs: FailureReason['jobs'],
  nameOf: NameOfJob = formatJobLabel,
) {
  const names = jobs.map((job) => quotedName(nameOf(job.job_id)))
  return names.length === 1
    ? `The job ${names[0]}`
    : `${counted(names.length, 'job')} (${listed(names)})`
}

function jobStory(jobs: FailureReason['jobs'], nameOf?: NameOfJob) {
  const again = jobs.every((job) => job.state === 'retrying')
  return `${namedJobs(jobs, nameOf)} ${again ? `${are(jobs.length)} running again now` : 'failed'}.`
}

/** What a reason stopped, and what that means for people using the tables. */
export function reasonStory(
  reason: FailureReason,
  {
    stopped = reason.stopped_count,
    jobs = standingJobs(reason),
    nameOf,
  }: {
    stopped?: number
    jobs?: FailureReason['jobs']
    nameOf?: NameOfJob
  } = {},
) {
  return [
    stopped ? tableStory(reason, stopped) : '',
    reason.missing_count ? `Still missing: ${missingWords(reason)}.` : '',
    jobs.length ? jobStory(jobs, nameOf) : '',
  ]
    .filter(Boolean)
    .join(' ')
}

function tableStory(reason: FailureReason, stopped: number) {
  if (reason.retrying_count === reason.stopped_count)
    return `${stoppedTables(reason, stopped)} ${are(stopped)} being ${filesIn(reason) >= reason.stopped_count ? 'written' : 'loaded'} again now.`
  const said =
    stopped === 1
      ? why[reason.kind]
          .replace(/^need /, 'needs ')
          .replace(/^read /, 'reads ')
          .replace('loading them', 'loading it')
      : why[reason.kind]
  const words =
    filesIn(reason) >= reason.stopped_count
      ? said.replace('loaded', 'written').replace('loading', 'writing')
      : said
  return `${stoppedTables(reason, stopped)} ${words} ${stillShown(reason, stopped)}.`
}
