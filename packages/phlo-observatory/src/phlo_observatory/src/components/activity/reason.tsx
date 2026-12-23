/** Says in words and with a sign why loads failed. */
import {
  CircleXIcon,
  Columns3Icon,
  FileCodeIcon,
  FileWarningIcon,
  LockKeyholeIcon,
  OctagonXIcon,
  Table2Icon,
  UnplugIcon,
} from 'lucide-react'
import { standingJobs } from '@/lib/reasons'
import { cn, formatJobLabel } from '@/lib/utils'
import { are, counted, listed, tableName, teamName } from '@/lib/words'
import type { LucideIcon } from 'lucide-react'
import type { FailureReason } from '@/lib/data/api/activity'

const icons: Record<FailureReason['kind'], LucideIcon> = {
  unreachable: UnplugIcon,
  refused: LockKeyholeIcon,
  stopped: OctagonXIcon,
  table: Table2Icon,
  column: Columns3Icon,
  check: CircleXIcon,
  row: FileWarningIcon,
  code: FileCodeIcon,
  error: CircleXIcon,
}

export function ProblemTile({
  Icon,
  tone = 'bad',
}: {
  Icon: LucideIcon
  tone?: 'bad' | 'warn' | 'ok'
}) {
  return (
    <span
      aria-hidden
      className={cn(
        'inline-flex size-[34px] shrink-0 items-center justify-center rounded-lg',
        tone === 'bad' && 'bg-bad-soft text-bad-text',
        tone === 'warn' && 'bg-warn-soft text-warn-ink',
        tone === 'ok' && 'bg-ok-soft text-ok-text',
      )}
    >
      <Icon className="size-4" />
    </span>
  )
}

export function ReasonTile({
  kind,
  fixed = false,
}: {
  kind: FailureReason['kind']
  fixed?: boolean
}) {
  return <ProblemTile Icon={icons[kind]} tone={fixed ? 'ok' : 'bad'} />
}

/** "38 tables in 3 teams", or the names when there are few. */
export function stoppedTables(reason: FailureReason, stopped: number) {
  if (stopped <= 3 && reason.affected.length >= stopped)
    return listed(reason.affected.slice(0, stopped).map(tableName))
  const teams = reason.teams
  const where =
    teams.length > 1
      ? ` in ${counted(teams.length, 'team')}`
      : teams[0]
        ? ` in ${teamName(teams[0].team)}`
        : ''
  return `${counted(stopped, 'table')}${where}`
}

const why: Record<FailureReason['kind'], string> = {
  unreachable: 'could not be loaded without it.',
  refused: 'could not be loaded: it did not accept the sign-in.',
  stopped: 'stopped part way because the process loading them was ended.',
  table: 'read from that table and stopped without it.',
  column: 'need that column and stopped without it.',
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
  if (never >= reason.stopped_count)
    return stopped === 1 ? 'It has never loaded' : 'They have never loaded'
  if (never && stopped > 1)
    return 'Those that loaded before still show what they last loaded'
  return stopped === 1
    ? 'It still shows what it last loaded'
    : 'They still show what they last loaded'
}

/** "The job export", or "3 jobs" with the names of a few. */
export function namedJobs(jobs: FailureReason['jobs']) {
  const names = jobs.map((job) => formatJobLabel(job.job_id))
  return names.length === 1
    ? `The job ${names[0]}`
    : `${counted(names.length, 'job')} (${listed(names)})`
}

function jobStory(jobs: FailureReason['jobs']) {
  const again = jobs.every((job) => job.state === 'retrying')
  return `${namedJobs(jobs)} ${again ? `${are(jobs.length)} running again now` : 'failed'}.`
}

/** What a reason stopped, and what that means for people using the tables. */
export function reasonStory(
  reason: FailureReason,
  stopped = reason.stopped_count,
  jobs = standingJobs(reason),
) {
  return [
    stopped ? tableStory(reason, stopped) : '',
    jobs.length ? jobStory(jobs) : '',
  ]
    .filter(Boolean)
    .join(' ')
}

function tableStory(reason: FailureReason, stopped: number) {
  if (reason.retrying_count === reason.stopped_count)
    return `${stoppedTables(reason, stopped)} ${are(stopped)} being loaded again now.`
  const said =
    stopped === 1
      ? why[reason.kind]
          .replace(/^need /, 'needs ')
          .replace(/^read /, 'reads ')
          .replace('loading them', 'loading it')
      : why[reason.kind]
  return `${stoppedTables(reason, stopped)} ${said} ${stillShown(reason, stopped)}.`
}
