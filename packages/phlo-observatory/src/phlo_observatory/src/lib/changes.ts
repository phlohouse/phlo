/** Says what a change to a model does to the tables, in sentences. */
import { are, counted, listed, number, sentence } from './words'
import type { MarkTone } from '@/components/ui/marks'
import type {
  Change,
  ChangeSummary,
  ChangeTry,
  ModelInChange,
  TriedTable,
} from './data/api/changes'

type Tone = 'neutral' | 'warn' | 'ok' | 'bad' | 'info'

export const stateWords: Record<
  ChangeSummary['state'],
  { words: string; tone: Tone }
> = {
  draft: { words: 'Draft', tone: 'neutral' },
  review: { words: 'Waits for a review', tone: 'warn' },
  approved: { words: 'Approved', tone: 'ok' },
  sent_back: { words: 'Needs another change', tone: 'warn' },
  live: { words: 'Live', tone: 'ok' },
  undone: { words: 'Undone', tone: 'neutral' },
  thrown_away: { words: 'Thrown away', tone: 'neutral' },
}

const triedWords: Record<
  NonNullable<ChangeSummary['tried']>,
  { words: string; tone: Tone }
> = {
  running: { words: 'Being tried', tone: 'info' },
  success: { words: 'Tried, it works', tone: 'neutral' },
  failed: { words: 'Tried, it fails', tone: 'bad' },
  interrupted: { words: 'The try was cut off', tone: 'warn' },
}

/** How far a change is. A draft says what its last try found. */
export const nowWords = ({
  state,
  tried,
}: Pick<ChangeSummary, 'state' | 'tried'>) =>
  state === 'draft' && tried ? triedWords[tried] : stateWords[state]

const last = (name: string) => name.split(/[./]/).at(-1) ?? name

export const tableOf = (table: string) => last(table)

type Said = Pick<ChangeSummary, 'note' | 'models'>

/** What was written about one of several models: "orders: Without the tests". */
const lineOf = (note: string, model: string) =>
  note
    .split('\n')
    .find((line) => line.startsWith(`${model}: `))
    ?.slice(model.length + 2)

/** The note without what it says of each model by itself. */
const wholeNote = ({ note, models }: Said) =>
  models.length > 1
    ? note
        .split('\n')
        .filter(
          (line) => !models.some(({ model }) => line.startsWith(`${model}: `)),
        )
        .join('\n')
        .trim()
    : (lineOf(note, models[0]?.model ?? '') ?? note).trim()

/** "Leave out cancelled orders", or what it is when nobody said why. */
export function changeTitle(change: Said) {
  const { models } = change
  const names = listed(models.map(({ model }) => last(model)))
  const allNew = models.every((item) => item.new)
  return (
    wholeNote(change)
      .split('\n')[0]
      .replace(/(?<!\.)\.$/, '') ||
    (models.length > 1
      ? allNew
        ? `New models: ${names}`
        : `Changes to ${names}`
      : allNew
        ? `A new model: ${names}`
        : `A change to ${names}`)
  )
}

/** What it is for, below its title. */
export const changeWhy = (change: Said) =>
  wholeNote(change).split('\n').slice(1).join('\n').trim()

/** What one of its models is for. */
export const modelWhy = ({ note, models }: Said, model: string) =>
  models.length > 1 ? (lineOf(note, model) ?? '') : ''

/** "it", or "all 3" of them. */
export const thing = ({ models }: Pick<ChangeSummary, 'models'>) =>
  models.length > 1 ? `all ${number(models.length)}` : 'it'

/** "1 line changes", "2 new lines, 1 gone" */
export function lineWords(added: number, removed: number) {
  if (added && added === removed)
    return `${counted(added, 'line')} ${added === 1 ? 'changes' : 'change'}`
  return [
    added ? counted(added, 'new line') : '',
    removed ? `${counted(removed, 'line')} gone` : '',
  ]
    .filter(Boolean)
    .join(', ')
}

/** The table that one of its models makes. */
export const ownTable = (model: string, run: ChangeTry | null) =>
  run?.tables.find((table) => last(table.table) === last(model))

/** The tables that are built from its models, and are none of them. */
export const furtherTables = (
  { models }: Pick<Change, 'models'>,
  run: ChangeTry | null,
) => {
  const own = new Set(models.map(({ model }) => last(model)))
  return (run?.tables ?? []).filter(({ table }) => !own.has(last(table)))
}

const isNew = (table: TriedTable) => table.rows_before === null

const columnsWords = (columns: Array<string>) =>
  `${are(columns.length, 'column', 'columns')} ${listed(columns)}`

/** What happened to the rows and columns of one table: "180 rows leave". */
export function tableWords(table: TriedTable) {
  if (table.same) return 'Exactly the same'
  if (isNew(table)) return `New, with ${counted(table.rows_after ?? 0, 'row')}`
  const parts = [
    table.removed
      ? `${counted(table.removed, 'row')} ${are(table.removed, 'leaves', 'leave')}`
      : '',
    table.added
      ? `${counted(table.added, 'row')} ${are(table.added, 'is', 'are')} new`
      : '',
    table.changed
      ? `${counted(table.changed, 'row')} ${are(table.changed, 'changes', 'change')}`
      : '',
    table.columns_added.length
      ? `new ${columnsWords(table.columns_added)}`
      : '',
    table.columns_removed.length
      ? `without ${columnsWords(table.columns_removed)}`
      : '',
    Object.keys(table.columns_retyped).length
      ? `another type for ${columnsWords(Object.keys(table.columns_retyped))}`
      : '',
  ].filter(Boolean)
  return sentence(parts.join(', ') || table.note || 'Different')
}

/** The tables that were not built. One whose checks fail was. */
const broken = (run: ChangeTry) =>
  run.assets.filter(
    (asset) => asset.status === 'failed' && !asset.failed_checks.length,
  )

export const didNotBuild = (run: ChangeTry) =>
  broken(run).length > 0 || (run.status === 'failed' && !run.tables.length)

export type ModelState = { tone: MarkTone; words: string }

/** How far one of its models is, and what the try found about it. */
export function modelState(
  change: Pick<Change, 'state' | 'undone_models'>,
  { model, builds, undone }: ModelInChange,
  run: ChangeTry | null,
): ModelState {
  if (undone || change.state === 'undone')
    return { tone: 'none', words: 'Undone' }
  if (!builds)
    return { tone: 'none', words: 'New words, and no table is built for it' }
  if (!run) return { tone: 'none', words: 'Not tried yet' }
  if (run.status === 'running')
    return { tone: 'now', words: 'Being built on a private copy' }
  if (!run.current && change.state !== 'live')
    return { tone: 'none', words: 'Not tried since the last edit' }
  return foundOut(model, run)
}

/** What a finished try found out about one model. */
function foundOut(model: string, run: ChangeTry): ModelState {
  const asset = run.assets.find(({ key }) => last(key) === last(model))
  if (asset?.failed_checks.length)
    return {
      tone: 'bad',
      words: `${counted(asset.failed_checks.length, 'check')} ${are(asset.failed_checks.length, 'fails', 'fail')}`,
    }
  if (asset?.status === 'failed' || run.error)
    return {
      tone: 'bad',
      words: sentence(asset?.reason ?? 'It can’t be built yet'),
    }
  const table = ownTable(model, run)
  if (!table)
    return run.status === 'success'
      ? { tone: 'ok', words: 'Works' }
      : { tone: 'none', words: 'Not built' }
  return {
    tone: 'ok',
    words: isNew(table)
      ? `Works, ${counted(table.rows_after ?? 0, 'row')}`
      : tableWords(table),
  }
}

/** The models that cannot go live as they are. */
export const failing = (
  change: Pick<Change, 'state' | 'undone_models' | 'models'>,
  run: ChangeTry | null,
) =>
  run?.current && run.status !== 'running'
    ? change.models.filter(
        (item) => modelState(change, item, run).tone === 'bad',
      )
    : []

/** How long the tables took to build on the copy. */
export const triedFor = (run: ChangeTry) =>
  run.assets.reduce((sum, asset) => sum + (asset.duration_seconds ?? 0), 0)

/** "145 rows changed, 74 are new and 3 left", over all the tables. */
export function rowsWords(tables: Array<TriedTable>) {
  const sum = (part: (table: TriedTable) => number) =>
    tables.reduce((all, table) => all + part(table), 0)
  const changed = sum((table) => table.changed ?? 0)
  const added = sum((table) =>
    isNew(table) ? (table.rows_after ?? 0) : table.added,
  )
  const removed = sum((table) => table.removed)
  const parts = [
    changed ? `${counted(changed, 'row')} changed` : '',
    added ? `${counted(added, 'row')} ${are(added, 'is', 'are')} new` : '',
    removed ? `${counted(removed, 'row')} left` : '',
  ].filter(Boolean)
  return parts.length ? `${listed(parts)}.` : ''
}

export type Verdict = {
  tone: 'ok' | 'bad' | 'warn'
  words: string
  about?: string
}

/** What a try already checked, so that the reviewer need not. */
export function verdicts(run: ChangeTry): Array<Verdict> {
  if (run.status === 'running' || run.status === 'interrupted') return []
  // Nothing was built, so there is nothing that could be right about it.
  if (didNotBuild(run)) return [{ tone: 'bad', words: 'It does not build' }]
  const checks = run.assets.flatMap((asset) =>
    asset.failed_checks.map((check) => `${last(asset.key)}: ${check}`),
  )
  const built = run.tables.length
  const added = run.tables.flatMap((table) => table.columns_added)
  const gone = run.tables.flatMap((table) =>
    [...table.columns_removed, ...Object.keys(table.columns_retyped)].map(
      (column) => `${last(table.table)}.${column}`,
    ),
  )
  return [
    {
      tone: 'ok',
      words: 'It builds',
      about: `${counted(built, 'table')}, on a private copy`,
    },
    checks.length
      ? {
          tone: 'bad',
          words: `${counted(checks.length, 'check')} ${are(checks.length, 'fails', 'fail')}`,
          about: listed(checks),
        }
      : { tone: 'ok', words: 'No check fails' },
    gone.length
      ? {
          tone: 'warn',
          words: 'Columns go or change type',
          about: `${listed(gone)}. Whatever reads them can break.`,
        }
      : added.length
        ? {
            tone: 'ok',
            words: `${counted(added.length, 'new column')}, none gone`,
            about: 'So nothing that reads these tables breaks',
          }
        : {
            tone: 'ok',
            words: 'No columns added or removed',
            about: 'So nothing that reads these tables breaks',
          },
  ]
}
