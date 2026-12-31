/** Says in words what people started here: what it is, how far it is, and how it ended. */
import { doneWords, leftWords, partsWords, shareDone } from './backfills'
import { span } from './time'
import {
  counted,
  listed,
  memory,
  number,
  sentence,
  stageName,
  tableName,
} from './words'
import type { Going, HostJob, StepState } from './data/api/host'
import type { Work, WorkItem } from './data/api/work'

type Details = HostJob['details']
type Words = {
  doing: string
  done: string
  /** How it reads when it did not work. */
  not: string
  /** What someone may want to know before they stop it. */
  stop?: string
}

const textOf = (value: Details[string] | undefined) =>
  typeof value === 'string' ? value : ''
const namesIn = ({ services }: Details) =>
  Array.isArray(services) ? listed(services.map(String)) : 'the services'
/** At the start of a line. The name of a service stays as it is. */
const theNames = (details: Details) =>
  Array.isArray(details.services) ? namesIn(details) : 'The services'
const toolIn = ({ name }: Details) => sentence(textOf(name) || 'the tool')
const phloIn = ({ to }: Details) => (textOf(to) ? `phlo ${textOf(to)}` : 'phlo')
const tableIn = ({ table }: Details) => textOf(table) || 'one table'

const nothingYet =
  'It can only stop before anything has changed, so everything stays as it was.'

const says: Record<string, (details: Details) => Words> = {
  'services.restart': (d) => ({
    doing: `Restarting ${namesIn(d)}`,
    done: `${theNames(d)} restarted`,
    not: `${theNames(d)} could not be restarted`,
  }),
  'services.stop': (d) => ({
    doing: `Stopping ${namesIn(d)}`,
    done: `${theNames(d)} stopped`,
    not: `${theNames(d)} could not be stopped`,
  }),
  'services.start.chosen': (d) => ({
    doing: `Starting ${namesIn(d)}`,
    done: `${theNames(d)} started`,
    not: `${theNames(d)} could not be started`,
  }),
  'services.start': () => ({
    doing: 'Starting the services',
    done: 'The services started',
    not: 'The services could not be started',
  }),
  'tools.add': (d) => ({
    doing: `Adding ${toolIn(d)}`,
    done: `${toolIn(d)} is added`,
    not: `${toolIn(d)} could not be added`,
  }),
  'tools.remove': (d) => ({
    doing: `Removing ${toolIn(d)}`,
    done: `${toolIn(d)} is removed`,
    not: `${toolIn(d)} could not be removed`,
  }),
  'tools.first': (d) => ({
    doing: `Making ${toolIn(d)} ready to use`,
    done: `${toolIn(d)} is ready to use`,
    not: `${toolIn(d)} could not be made ready`,
  }),
  'backups.create': () => ({
    doing: 'Backing up the lakehouse',
    done: 'The lakehouse is backed up',
    not: 'The backup could not be made',
    stop: 'The copy that is being made is thrown away. The backups you have stay.',
  }),
  'backups.run': () => ({
    doing: 'Making the scheduled backup',
    done: 'The scheduled backup is made',
    not: 'The scheduled backup could not be made',
    stop: 'The copy that is being made is thrown away. The backups you have stay.',
  }),
  'backups.check': () => ({
    doing: 'Checking a backup',
    done: 'The backup is whole',
    not: 'The backup did not pass the check',
    stop: 'Nothing has changed. You can check it again later.',
  }),
  'backups.restore': () => ({
    doing: 'Going back to a backup',
    done: 'The lakehouse is as it was in the backup',
    not: 'phlo could not go back to the backup',
  }),
  'backups.table': (d) => ({
    doing: `Getting ${tableIn(d)} from a backup`,
    done: `${textOf(d.as_name) || tableIn(d)} is back from the backup`,
    not: `${sentence(tableIn(d))} could not be brought back`,
  }),
  'upgrades.apply': (d) => ({
    doing: `Upgrading to ${phloIn(d)}`,
    done: textOf(d.to)
      ? `This lakehouse runs ${phloIn(d)} now`
      : 'phlo is upgraded',
    not: 'The upgrade did not work',
    stop: nothingYet,
  }),
  'upgrades.packages': () => ({
    doing: 'Upgrading phlo’s packages',
    done: 'This lakehouse has the newest packages now',
    not: 'The upgrade did not work',
    stop: nothingYet,
  }),
  'upgrades.rollback': (d) => ({
    doing: `Going back to ${textOf(d.to) ? phloIn(d) : 'the phlo before'}`,
    done: textOf(d.to)
      ? `This lakehouse runs ${phloIn(d)} again`
      : 'The phlo before is back',
    not: 'phlo could not go back',
  }),
  'moves.go': (d) => ({
    doing: `Moving to a ${textOf(d.to)}`,
    done: `This lakehouse is a ${textOf(d.to)} now`,
    not: 'The move did not work',
  }),
  'moves.undo': () => ({
    doing: 'Going back to the stack before',
    done: 'The stack before is back',
    not: 'phlo could not go back to the stack before',
  }),
  'changes.try': () => ({
    doing: 'Trying a change on a copy',
    done: 'The change was tried',
    not: 'The try did not work',
  }),
  'changes.live': () => ({
    doing: 'Putting a change live',
    done: 'The change is live',
    not: 'The change could not go live',
  }),
  'changes.undo': () => ({
    doing: 'Undoing a change',
    done: 'The change is undone',
    not: 'The change could not be undone',
  }),
  'storage.tidy': () => ({
    doing: 'Tidying tables',
    done: 'The tables are tidy',
    not: 'The tables could not be tidied',
  }),
  'storage.tidy.all': () => ({
    doing: 'Tidying every table',
    done: 'Every table is tidy',
    not: 'Not every table could be tidied',
  }),
  'retention.run': () => ({
    doing: 'Deleting old data',
    done: 'Old data is deleted',
    not: 'Not all old data could be deleted',
  }),
  'exports.deliver': (d) => ({
    doing: `Sending ${tableName(textOf(d.asset))} again`,
    done: `${tableName(textOf(d.asset))} is sent`,
    not: `${tableName(textOf(d.asset))} could not be sent`,
  }),
}

/** What a request to the lakehouse's computer is called. Others go by the name phlo gives them. */
export const jobWords = ({
  kind,
  details,
  title,
}: Pick<HostJob, 'kind' | 'details' | 'title'>): Words =>
  Object.hasOwn(says, kind)
    ? says[kind](details)
    : { doing: title, done: `${title}: done`, not: `${title}: it did not work` }

/** Everything stops for these, so someone who starts one wants to see all of it. */
const large = /^(upgrades|moves)\.|^backups\.restore$/
export const opensItsPage = (kind: string) => large.test(kind)

/** What can be asked for once more as it was, without anything that someone has to fill in. */
const repeatable =
  /^(services\.(restart|stop|start.*)|backups\.(create|check)|tools\.(add|remove)|exports\.deliver)$/
export const canRepeat = (kind: string) => repeatable.test(kind)

const jobStates: Record<HostJob['state'], StepState> = {
  waiting: 'running',
  running: 'running',
  done: 'worked',
  failed: 'failed',
  refused: 'failed',
  interrupted: 'failed',
  stopped: 'stopped',
}
export const jobState = ({ state }: Pick<HostJob, 'state'>) => jobStates[state]

const runStates = {
  waiting: 'running',
  running: 'running',
  worked: 'worked',
  failed: 'failed',
  cancelled: 'stopped',
} as const satisfies Record<string, StepState>

/** "0.4 s", but never "0.0 s". */
export const took = (seconds: number) =>
  seconds < 0.1 ? 'under 0.1 s' : span(seconds)

/** "14 s so far, mostly 30 s", as far as that is known. */
export function timeWords(sofar: number | null, usual: number | null) {
  const mostly = usual === null ? '' : `mostly ${took(usual)}`
  if (sofar === null) return mostly && `It takes ${mostly}`
  return [`${span(Math.max(sofar, 0))} so far`, mostly]
    .filter(Boolean)
    .join(', ')
}

/** "612 MB of 1.1 GB" while images are downloaded. */
export const fetchedWords = ({
  fetched_bytes: fetched,
  fetching_bytes: whole,
}: Pick<Going, 'fetched_bytes' | 'fetching_bytes'>) =>
  fetched === null
    ? null
    : whole && whole > fetched
      ? `${memory(fetched, null)} of ${memory(whole, null)}`
      : memory(fetched, null)

/** The step that something is at, and which one that is. */
export function atStep({ steps, all_known: known }: Going) {
  const at = steps.findIndex(({ state }) => state === 'running')
  if (at < 0) return null
  const { name, about } = steps[at]
  return {
    name,
    about,
    number: at + 1,
    of: known ? steps.length : null,
  }
}

const seconds = (from: string | null, to: string) =>
  from === null ? null : (Date.parse(to) - Date.parse(from)) / 1000

/** What it is doing, and for how long. */
function goingAbout({ going, started_at: from }: HostJob, now: string) {
  if (going?.stopping) return 'It is being stopped.'
  const at = going && atStep(going)
  const fetched = going && fetchedWords(going)
  const step = at
    ? `${at.name}${at.of ? `, ${at.number} of ${at.of}` : ''}`
    : ''
  return full([
    fetched ? `Downloading, ${fetched}` : step,
    timeWords(seconds(from, now), going?.usual_seconds ?? null),
  ])
}

const full = (parts: Array<string>) =>
  parts
    .filter(Boolean)
    .map((words) => `${words}.`)
    .join(' ')

function overAbout({
  state,
  said,
  started_at: from,
  finished_at: to,
}: HostJob) {
  const first = sentence(said?.trim().split('\n')[0] ?? '')
  if (state !== 'done')
    return first || (state === 'stopped' ? 'Someone stopped it.' : '')
  const lasted = to && seconds(from, to)
  return [typeof lasted === 'number' ? `It took ${took(lasted)}.` : '', first]
    .filter(Boolean)
    .join(' ')
}

export function jobAbout(job: HostJob, now: string): string {
  const { state, left_alone: alone } = job
  if (state === 'waiting')
    return alone
      ? 'It starts when phlo’s helper on the lakehouse’s computer runs again.'
      : 'Waiting for its turn.'
  if (alone)
    return 'phlo’s helper on the lakehouse’s computer stopped before this was over.'
  return state === 'running' ? goingAbout(job, now) : overAbout(job)
}

/** One thing in the bar. */
export type Told = {
  item: WorkItem
  state: StepState
  title: string
  about: string
  /** From 0 to 1. Null when nobody knows, and once it is over. */
  share: number | null
  /** How long it has been going on, or took, in seconds. */
  seconds: number | null
  canStop: boolean
  /** The address of its page. */
  path: string
}

type NameOfJob = (id: string) => string

function tellJob(item: WorkItem, job: HostJob, now: string): Told {
  const words = jobWords(job)
  const state = jobState(job)
  return {
    item,
    state,
    title:
      state === 'running'
        ? words.doing
        : state === 'worked'
          ? words.done
          : state === 'stopped'
            ? `${words.doing}: stopped`
            : words.not,
    about: jobAbout(job, now),
    share: job.going?.share ?? null,
    seconds: seconds(job.started_at, job.finished_at ?? now),
    canStop: job.going?.can_stop === true && !job.going.stopping,
    path: jobPath(job),
  }
}

export const jobPath = ({ id, kind, details }: HostJob) =>
  kind.startsWith('changes.') && textOf(details.change)
    ? `/changes/${encodeURIComponent(textOf(details.change))}`
    : `/work/${id}`

/** Only what is over is all of it, however long it takes. */
const nearly = 0.95

const beingStopped =
  'It is being stopped. What is loading now may finish first.'

type Run = NonNullable<WorkItem['run']>

type Shared = Pick<Told, 'item' | 'state' | 'canStop' | 'seconds'>

function tellLoad(
  shared: Shared,
  load: NonNullable<Run['backfill']>,
  name: string,
  reason: string | null,
): Told {
  const { item, state } = shared
  const days = `${partsWords(load)} of ${name}`
  const left = item.over ? null : leftWords(load)
  const why = state === 'failed' && reason ? sentence(reason) : ''
  return {
    ...shared,
    title: {
      running: `Loading ${days}`,
      worked: `${days} are loaded`,
      failed: `Not all ${days} could be loaded`,
      stopped: `Loading ${days}: stopped`,
    }[state as (typeof runStates)[Run['state']]],
    about: item.stopping
      ? beingStopped
      : full([
          [doneWords(load), left && `${left} left`].filter(Boolean).join(', '),
          why,
        ]),
    share: shareDone(load),
    path: `/runs/loads/${encodeURIComponent(load.id)}`,
  }
}

/** By its time or its tables, whichever is further. */
function shareOf(item: WorkItem, run: Run, sofar: number | null) {
  const { usual_seconds: usual, tables_done: done } = item
  const share = Math.max(
    usual && sofar ? sofar / usual : 0,
    run.table_count > 1 ? done / run.table_count : 0,
  )
  return share > 0 ? Math.min(share, nearly) : null
}

const titles = {
  tables: (name: string, many: boolean) => ({
    running: `Updating ${name}`,
    worked: `${name} ${many ? 'are' : 'is'} up to date`,
    failed: `${name} could not ${many ? 'all ' : ''}be updated`,
    stopped: `Updating ${name}: stopped`,
  }),
  job: (name: string) => ({
    running: `Running ${name}`,
    worked: `${name} is done`,
    failed: `${name} did not work`,
    stopped: `Running ${name}: stopped`,
  }),
}

function tellRun(
  item: WorkItem,
  run: Run,
  now: string,
  nameOf: NameOfJob,
): Told {
  const { tables, table_count: count } = run
  const name = tables.length
    ? listed(tables.map(tableName), count)
    : nameOf(run.job_id)
  const state = runStates[run.state]
  const sofar = run.duration_seconds ?? seconds(run.started_at, now)
  const shared = {
    item,
    state,
    seconds: sofar,
    canStop: !item.over && !item.stopping,
  }
  if (run.backfill) return tellLoad(shared, run.backfill, name, run.reason)
  const title = tables.length
    ? titles.tables(name, count > 1)
    : titles.job(name)
  return {
    ...shared,
    title: title[state],
    about: runAbout(item, run, sofar),
    share: shareOf(item, run, sofar),
    path: `/runs/${encodeURIComponent(run.run_id)}`,
  }
}

/** "18 rows. 10 of 10 checks passed." */
export function cameTo({
  rows,
  checks_passed: passed,
  checks_failed: failed,
}: Pick<WorkItem, 'rows' | 'checks_passed' | 'checks_failed'>) {
  const checks = passed + failed
  return [
    rows === null ? '' : counted(rows, 'row'),
    checks ? `${number(passed)} of ${counted(checks, 'check')} passed` : '',
  ].filter(Boolean)
}

/** The stage of its only table, or the table that it is at. */
const atWords = (doing: string | null) =>
  !doing ? '' : doing.includes('/') ? tableName(doing) : stageName(doing)

function runAbout(item: WorkItem, run: Run, sofar: number | null) {
  const { tables_done: done } = item
  const why = run.reason ? sentence(run.reason) : ''
  const lasted = sofar === null ? '' : `It took ${took(sofar)}`
  if (item.stopping) return beingStopped
  switch (run.state) {
    case 'waiting':
      return 'Waiting for its turn.'
    case 'failed':
      return full([why])
    case 'cancelled':
      return full([lasted])
    case 'worked':
      return full([lasted, ...cameTo(item)])
    case 'running': {
      const many =
        run.table_count > 1 &&
        `${number(done)} of ${number(run.table_count)} done`
      return full([
        [atWords(item.doing), many].filter(Boolean).join(', '),
        timeWords(sofar, item.usual_seconds),
      ])
    }
  }
}

export const tell = (item: WorkItem, now: string, nameOf: NameOfJob): Told => {
  const told = item.job
    ? tellJob(item, item.job, now)
    : item.run && tellRun(item, item.run, now, nameOf)
  if (told) return item.over ? { ...told, share: null } : told
  throw new Error(`phlo said nothing about ${item.id}.`)
}

/** What this browser has shown to the end, so that it need not say it again. */
export type Seen = {
  /** What was over before this says nothing new. */
  since: string
  ids: Array<string>
}

const endOf = ({ run, job }: WorkItem) =>
  job?.finished_at ?? run?.ended_at ?? null

const subject = ({ what, run, job }: WorkItem) =>
  JSON.stringify(
    job
      ? [job.kind, job.details]
      : [what, run?.job_id, run?.tables.toSorted(), run?.partition],
  )

/**
 * What the bar is about: all that goes on, and the results that someone has not closed yet.
 * A failure stays until it is closed, or the same worked since. Of what went well, only the
 * last says so, and only when nothing else is going on.
 */
export function inTheBar({ items }: Pick<Work, 'items'>, seen: Seen) {
  const going = items.filter(({ over }) => !over)
  const ended = items.filter(
    (item) =>
      item.over &&
      item.mine &&
      Date.parse(endOf(item) ?? '') > Date.parse(seen.since),
  )
  const results = ended.filter((item) => {
    const at = items.indexOf(item)
    return (
      !seen.ids.includes(item.id) &&
      !items.slice(0, at).some((newer) => subject(newer) === subject(item))
    )
  })
  const bad = results.filter(
    ({ run, job }) =>
      (job ? jobState(job) : run && runStates[run.state]) === 'failed',
  )
  if (going.length) return [...going, ...bad]
  // One from before the last says nothing new, also once the last was looked at.
  const last = ended.toSorted((a, b) =>
    (endOf(b) ?? '').localeCompare(endOf(a) ?? ''),
  )[0]
  return results.includes(last)
    ? [last, ...bad.filter(({ id }) => id !== last.id)]
    : bad
}

/** A name that people know, and not the number that a sign-in service gives someone. */
const readable = (name: string | null) =>
  name !== null &&
  name.length <= 48 &&
  !/[0-9a-f]{8}-?[0-9a-f]{4}|:/i.test(name)
    ? name
    : 'someone'
export const whoAsked = ({
  mine,
  asked_by: by,
}: Pick<WorkItem, 'mine' | 'asked_by'>) => (mine ? 'you' : readable(by))

/** "You started 2, and sam@shop started 1." */
export function whoStarted(items: Array<WorkItem>) {
  const by = new Map<string, number>()
  for (const item of items)
    by.set(whoAsked(item), (by.get(whoAsked(item)) ?? 0) + 1)
  const parts = [...by]
    .toSorted(([a], [b]) => Number(b === 'you') - Number(a === 'you'))
    .map(([who, many]) => `${who} started ${number(many)}`)
  // Someone who started all of it knows.
  if (!parts.length || (by.size === 1 && by.has('you'))) return ''
  return `${sentence(listed(parts))}.`
}
