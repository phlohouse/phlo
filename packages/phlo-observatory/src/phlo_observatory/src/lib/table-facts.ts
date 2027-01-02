/** Works out what a table's own page says from what was read about it. */
import { moment } from './time'
import { are, counted, number } from './words'
import type {
  AssetChecks,
  AssetSchemaHistory,
  AssetSnapshots,
  TableAccess,
} from './data/api/assets'
import type { TableAbout } from './data/api/tables'
import type { Tone } from './data/types'

export type Fact = { tone: Tone; words: string; more: string }

const units = [
  { seconds: 86_400, one: 'day' },
  { seconds: 3600, one: 'hour' },
  { seconds: 60, one: 'minute' },
]

/** "every day", "every 6 hours" */
export function every(seconds: number) {
  const unit =
    units.find((each) => seconds % each.seconds === 0) ?? units.at(-1)
  if (!unit) return ''
  const times = Math.round(seconds / unit.seconds)
  return times === 1 ? `every ${unit.one}` : `every ${times} ${unit.one}s`
}

/** Whether a table is up to date, and why phlo says so. */
export function freshness(
  { table, stopped_by: stop, next_at: next }: TableAbout,
  zone: string,
  now: string,
): Fact {
  const loaded = table.updated_at
    ? `Loaded ${moment(table.updated_at, zone, now)}`
    : 'It has never loaded'
  const again = next ? `, loads again ${moment(next, zone, now)}` : ''
  const expected = table.late_after_seconds
  const often = expected ? `, expected ${every(expected)}` : ''
  switch (table.state) {
    case 'off':
      return { tone: 'neutral', words: 'It’s turned off', more: loaded }
    case 'stopped':
      return stop?.retrying
        ? { tone: 'warn', words: 'It’s being loaded again', more: loaded }
        : { tone: 'bad', words: 'No, the last load failed', more: loaded }
    case 'late':
      return { tone: 'bad', words: 'No, it’s late', more: loaded + often }
    case 'never_loaded':
      return {
        tone: 'neutral',
        words: 'It has never loaded',
        more: next
          ? `Loads ${moment(next, zone, now)}`
          : 'Nothing has loaded it yet',
      }
    case 'up_to_date':
      return expected
        ? { tone: 'ok', words: 'Yes', more: loaded + (again || often) }
        : {
            tone: 'ok',
            words: 'Its last load worked',
            more: `${loaded}${again || '. Nobody has said how often it should load'}`,
          }
  }
}

type Execution = AssetChecks['executions'][number]
type Outcome = 'passed' | 'failed' | 'broken' | 'not_run' | 'not_known'
export type Check = {
  name: string
  words: string
  outcome: Outcome
  at: string | null
  /** The latest results, oldest first. */
  history: Array<Execution>
  /** How many rows were wrong, when the check counted them. */
  wrong: number | null
}

const outcome = (execution: Execution | undefined): Outcome =>
  !execution
    ? 'not_run'
    : execution.passed === null
      ? 'broken'
      : execution.passed
        ? 'passed'
        : 'failed'

/** "not_null_id" as "Not null id", when nobody has said what a check is for. */
const plain = (name: string) => {
  const words = name.replaceAll(/[_.]+/g, ' ').trim()
  return words.charAt(0).toUpperCase() + words.slice(1)
}

export function checksOf({
  definitions,
  executions,
  history: kept,
}: AssetChecks) {
  // Results that may belong to another environment's table say nothing about this one.
  const unmatched = new Set(kept.unverifiable_checks)
  return definitions.map(({ name, description }): Check => {
    const history = (unmatched.has(name) ? [] : executions)
      .filter((execution) => execution.check_name === name)
      .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp))
      .slice(-20)
    const last = history.at(-1)
    const wrong = last?.metadata.find(({ label }) => label === 'failed_count')
    return {
      name,
      words: description ?? plain(name),
      outcome: unmatched.has(name) ? 'not_known' : outcome(last),
      at: last?.timestamp ?? null,
      history,
      wrong: typeof wrong?.value === 'number' ? wrong.value : null,
    }
  })
}

export const outcomeWords: Record<Outcome, { words: string; tone: Tone }> = {
  passed: { words: 'Passes', tone: 'ok' },
  failed: { words: 'Fails', tone: 'bad' },
  broken: { words: 'Could not run', tone: 'warn' },
  not_run: { words: 'Not run yet', tone: 'neutral' },
  not_known: { words: 'Not known', tone: 'neutral' },
}

/** Whether a table is right, as far as its checks say. */
export function rightness(
  checks: Array<Check>,
  zone: string,
  now: string,
): Fact {
  if (!checks.length)
    return {
      tone: 'neutral',
      words: 'Nobody has said',
      more: 'It has no checks yet',
    }
  const last = checks
    .flatMap(({ at }) => at ?? [])
    .sort()
    .at(-1)
  const more = last
    ? `Last checked ${moment(last, zone, now)}`
    : 'Checks run each time it loads'
  const having = (wanted: Outcome) =>
    checks.filter((check) => check.outcome === wanted).length
  const all = checks.length
  for (const [wanted, one, many] of [
    ['failed', 'fails', 'fail'],
    ['broken', 'could not run', 'could not run'],
  ] as const) {
    const found = having(wanted)
    if (found)
      return {
        tone: outcomeWords[wanted].tone,
        words:
          all === 1
            ? `Its check ${one}`
            : `${number(found)} of ${number(all)} checks ${are(found, one, many)}`,
        more,
      }
  }
  const passed = having('passed')
  if (!passed) return { tone: 'neutral', words: 'Not checked yet', more }
  return {
    tone: 'ok',
    words:
      passed < all
        ? `${number(passed)} of ${number(all)} checks pass`
        : all === 1
          ? 'Its check passes'
          : `All ${number(all)} checks pass`,
    more,
  }
}

const kinds: Array<[RegExp, string]> = [
  [/list|array|\[\]/i, 'List'],
  [/struct|row|map|json/i, 'Several values'],
  [/bool/i, 'Yes or no'],
  [/timestamp|datetime/i, 'Date and time'],
  [/^date$/i, 'Date'],
  [/^time/i, 'Time'],
  [/int|long/i, 'Whole number'],
  [/decimal|numeric|double|float|real|number/i, 'Number'],
  [/char|string|text|uuid/i, 'Text'],
]

/** What a column holds, for someone who does not know the engine's types. */
export const typeWords = (type: string | null | undefined) =>
  (type && kinds.find(([pattern]) => pattern.test(type))?.[1]) ?? 'Not known'

export const isNumber = (type: string | null | undefined) =>
  ['Whole number', 'Number'].includes(typeWords(type))

/** A value as text, for a cell. */
export function cellText(value: unknown) {
  if (value === null || value === undefined) return ''
  // Without the noise that sums of fractions end in: 13.540000000000001
  if (typeof value === 'number' && !Number.isInteger(value))
    return String(Number(value.toPrecision(15)))
  return typeof value === 'object' ? JSON.stringify(value) : String(value)
}

/** Columns that tools add for their own use start with an underscore. */
export const isBookkeeping = (column: { name: string }) =>
  column.name.startsWith('_')

export type HiddenColumns = {
  masks: Map<string, string | null>
  rows: boolean
}

/** The masks for columns of a table. A rule can name one that it has no more, or not yet. */
export function masksOf(
  policy: TableAccess['policies'][number],
  columns: ReadonlyArray<{ name: string }>,
) {
  const there = new Set(columns.map(({ name }) => name.toLowerCase()))
  return policy.column_masks.filter(
    ({ column }) => !there.size || there.has(column.toLowerCase()),
  )
}

/** What is hidden from whoever looks at a table with these columns in Observatory now. */
export function hiddenHere(
  access: TableAccess | null,
  columns: ReadonlyArray<{ name: string }>,
): HiddenColumns | null {
  const policy = access?.hidden_from_you
  if (!policy || access.status !== 'protected') return null
  const here = access.enforcers
    .filter((enforcer) => enforcer.selected)
    .flatMap((enforcer) => enforcer.surfaces)
    .some(
      (surface) => surface.in_observatory && surface.applies_to !== 'nobody',
    )
  const masks = new Map(
    masksOf(policy, columns).map(({ column, mask }) => [
      column.toLowerCase(),
      mask,
    ]),
  )
  const rows = policy.row_filter !== null
  return here && (masks.size || rows) ? { masks, rows } : null
}

/** "2 columns are hidden from you. Every row is still there." */
export function hiddenWords({ masks, rows }: HiddenColumns) {
  const columns = masks.size
    ? `${counted(masks.size, 'column')} ${are(masks.size)} hidden from you`
    : null
  if (columns && rows) return `${columns}, and so are some rows.`
  return columns
    ? `${columns}. Every row is still there.`
    : 'Some rows are hidden from you.'
}

type SchemaVersion = AssetSchemaHistory['items'][number]
export type SchemaChange = { id: number; first: boolean; words: Array<string> }

/** What each version of a table's columns changed, newest first. */
export function schemaChanges(versions: Array<SchemaVersion>) {
  return [...versions]
    .sort((a, b) => a.schema_id - b.schema_id)
    .map((version, index, all): SchemaChange => {
      const before = all[index - 1]
      if (!before)
        return {
          id: version.schema_id,
          first: true,
          words: [`Started with ${counted(version.fields.length, 'column')}`],
        }
      const old = new Map(before.fields.map((field) => [field.name, field]))
      const names = new Set(version.fields.map((field) => field.name))
      return {
        id: version.schema_id,
        first: false,
        words: [
          ...version.fields
            .filter((field) => !old.has(field.name))
            .map((field) => `Added ${field.name}`),
          ...before.fields
            .filter((field) => !names.has(field.name))
            .map((field) => `Removed ${field.name}`),
          ...version.fields.flatMap((field) => {
            const was = old.get(field.name)
            return was && was.type !== field.type
              ? `Changed ${field.name} from ${was.type} to ${field.type}`
              : []
          }),
        ],
      }
    })
    .filter((change) => change.words.length)
    .reverse()
}

type Version = AssetSnapshots['items'][number]
export type Happening = {
  id: string
  at: string
  words: string
  failed: boolean
  run: string | null
  partition: string | null
  /** Rows there were afterwards. */
  rows: number | null
  version: Version | null
}

const amount = (version: Version, key: string) => {
  const value = Number(version.summary[key])
  return version.summary[key] !== undefined && Number.isFinite(value)
    ? value
    : null
}

/** What a version did, from how many rows it and the one before it had: "40 more rows" */
function differenceWords(version: Version, before: Version | undefined) {
  const rows = amount(version, 'total-records')
  if (rows !== null && version.parent_id === null)
    return `Began with ${rows ? counted(rows, 'row') : 'no rows'}`
  const had = before ? amount(before, 'total-records') : null
  if (rows === null || had === null) return 'Changed the table'
  if (rows === had) return 'Same number of rows'
  return rows > had
    ? counted(rows - had, 'more row')
    : counted(had - rows, 'fewer row')
}

/** "Added 40 rows and took 12 away" */
function versionWords(version: Version, before: Version | undefined) {
  const added = amount(version, 'added-records')
  const removed = amount(version, 'deleted-records')
  if (added && removed)
    return `Added ${counted(added, 'row')} and took ${number(removed)} away`
  if (added) return `Added ${counted(added, 'row')}`
  if (removed) return `Took ${counted(removed, 'row')} away`
  if (added === null && removed === null)
    return differenceWords(version, before)
  return version.operation === 'append' ? 'Added no rows' : 'Changed the table'
}

/** A lakehouse that does not say which run wrote a version: the one that ran then, if there was only one. */
function runDuring({ runs }: TableAbout, at: number) {
  const then = runs.filter((run) => {
    const ended = Date.parse(run.at)
    return (
      run.duration_seconds !== null &&
      at <= ended &&
      at >= ended - run.duration_seconds * 1000
    )
  })
  return then.length === 1 ? then[0] : undefined
}

/** Each version of a table with the run that made it, and each try that failed. */
export function happenings(about: TableAbout, versions: AssetSnapshots | null) {
  const runs = new Map(about.runs.map((run) => [run.run_id, run]))
  const byId = new Map(
    versions?.items.map((version) => [version.snapshot_id, version]),
  )
  const made = (versions?.items ?? []).map((version): Happening => {
    const person = version.summary['phlo.changed_by']
    const run =
      version.summary['phlo.run_id'] ??
      (person ? null : runDuring(about, version.timestamp_ms)?.run_id) ??
      null
    const words = versionWords(version, byId.get(version.parent_id ?? ''))
    return {
      id: version.snapshot_id,
      at: new Date(version.timestamp_ms).toISOString(),
      words: person ? `${words}, with SQL by ${person}` : words,
      failed: false,
      run,
      partition:
        version.summary['phlo.partition'] ??
        (run ? runs.get(run)?.partition : null) ??
        null,
      rows: amount(version, 'total-records'),
      version,
    }
  })
  const known = new Set(made.map(({ run }) => run))
  const others = about.runs
    .filter((run) => run.state === 'failed' || !known.has(run.run_id))
    .map((run): Happening => ({
      id: run.run_id,
      at: run.at,
      words:
        run.state === 'failed'
          ? (run.reason ?? 'It failed')
          : (about.table.kind === 'file' ? fileWords : runWords)[run.state],
      failed: run.state === 'failed',
      run: run.run_id,
      partition: run.partition,
      rows: null,
      version: null,
    }))
  return [...made, ...others].sort(
    (a, b) => Date.parse(b.at) - Date.parse(a.at),
  )
}

const runWords = {
  worked: 'Loaded',
  running: 'Loading now',
  waiting: 'Waiting to load',
  cancelled: 'Cancelled',
}
const fileWords: typeof runWords = {
  worked: 'Written',
  running: 'Being written now',
  waiting: 'Waiting to be written',
  cancelled: 'Cancelled',
}

// Names that mean something else in SQL unless they are in quotes.
const sqlWords = new Set(
  `all and as asc between by case check column create cross current date default delete desc
  distinct drop else end except exists false for foreign from full group having in inner insert
  interval into is join key left like limit natural not null offset on or order outer primary
  references right row rows select set table then time timestamp to true union unique update user
  using values when where with`.split(/\s+/),
)

/** The name of a table or a column in a query. */
export const inSql = (relation: string) =>
  relation
    .split('.')
    .map((part) =>
      /^[a-z_][a-z0-9_]*$/.test(part) && !sqlWords.has(part)
        ? part
        : `"${part.replaceAll('"', '""')}"`,
    )
    .join('.')

/** 5.5 KB */
export function size(bytes: number) {
  const scale = ['bytes', 'KB', 'MB', 'GB', 'TB']
  let value = bytes
  let unit = 0
  while (value >= 1000 && unit < scale.length - 1) {
    value /= 1000
    unit += 1
  }
  return `${value.toLocaleString('en-GB', { maximumFractionDigits: 1 })} ${scale[unit]}`
}
