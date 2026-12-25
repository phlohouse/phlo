/** Says what a change to a model does to the tables, in sentences. */
import { are, counted, listed, number } from './words'
import type {
  Change,
  ChangeSummary,
  ChangeTry,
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

/** "Leave out cancelled orders", or what it is when nobody said why. */
export const changeTitle = ({
  note,
  model,
  new_model: isNew,
}: Pick<ChangeSummary, 'note' | 'model' | 'new_model'>) =>
  note.split('\n')[0].trim() ||
  (isNew ? `A new model: ${last(model)}` : `A change to ${last(model)}`)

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

export const tableOf = (table: string) => last(table)

/** The table that the changed model itself makes comes first. */
export function triedTables(change: Pick<Change, 'model'>, run: ChangeTry) {
  const own = (table: TriedTable) => last(table.table) === last(change.model)
  return [...run.tables].sort(
    (a, b) =>
      Number(own(b)) - Number(own(a)) || Number(a.same) - Number(b.same),
  )
}

const isNew = (table: TriedTable) => table.rows_before === null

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
    table.columns_added.length ? `new: ${listed(table.columns_added)}` : '',
    table.columns_removed.length
      ? `gone: ${listed(table.columns_removed)}`
      : '',
    Object.keys(table.columns_retyped).length
      ? `another type: ${listed(Object.keys(table.columns_retyped))}`
      : '',
  ].filter(Boolean)
  return parts.join(', ') || table.note || 'Different'
}

/** The tables that were not built. One whose checks fail was. */
const broken = (run: ChangeTry) =>
  run.assets.filter(
    (asset) => asset.status === 'failed' && !asset.failed_checks.length,
  )

const didNotBuild = (run: ChangeTry) =>
  broken(run).length > 0 || (run.status === 'failed' && !run.tables.length)

/** What happens to the table of the model itself, or what happened once it is live. */
function ownWords(table: TriedTable, others: number, live: boolean) {
  const name = last(table.table)
  const would = (now: string, then: string) => (live ? then : `would ${now}`)
  if (isNew(table))
    return `${name} ${would('have', 'has')} ${counted(table.rows_after ?? 0, 'row')}`
  if (table.removed && !table.added)
    return `${counted(table.removed, 'row')} ${would('leave', 'left')} ${name}`
  if (table.added && !table.removed)
    return `${name} ${would('get', 'got')} ${counted(table.added, 'more row')}`
  if (table.changed && !table.added)
    return `${counted(table.changed, 'row')} of ${name} ${would('change', 'changed')}`
  return others
    ? `${name} and what is built from it ${would('change', 'changed')}`
    : `${name} ${would('change', 'changed')}`
}

/** The one sentence that says what a try found. */
export function headline(
  change: Pick<Change, 'model' | 'state'>,
  run: ChangeTry,
) {
  const live = change.state === 'live'
  if (run.status === 'running') return 'It is being built on a private copy'
  if (run.status === 'interrupted') return 'The try was cut off'
  if (didNotBuild(run)) {
    const failed = broken(run)
    return failed.length
      ? `${listed(failed.map((asset) => last(asset.key)))} would not build`
      : 'It did not build'
  }
  const [first, ...others] = triedTables(change, run)
  const different = run.tables.filter((table) => !table.same)
  if (!different.length)
    return live ? 'No table changed' : 'No table would change'
  if (first.same)
    return `${counted(different.length, 'table')} built from it ${live ? 'changed' : 'would change'}`
  return ownWords(first, others.length, live)
}

/** Exported files are neither tried nor written again with a change. */
export const filesWords = (files: Array<string>) =>
  files.length
    ? `The ${files.length === 1 ? 'file' : 'files'} ${listed(files.map(last))} ${are(files.length, 'keeps its', 'keep their')} old rows until the next run.`
    : ''

/** What stands below the headline. */
export function downstreamWords(
  change: Pick<Change, 'model'>,
  run: ChangeTry,
  files: Array<string> = [],
) {
  const [, ...others] = triedTables(change, run)
  const different = others.filter((table) => !table.same).length
  const many = others.length === 1 ? 'table' : counted(others.length, 'table')
  const rest = !others.length
    ? files.length
      ? 'No other table is built from it.'
      : 'Nothing else is built from it.'
    : !different
      ? `The ${many} built from it ${are(others.length, 'stays', 'stay')} the same.`
      : others.length === 1
        ? 'The table built from it changes too.'
        : `${number(different)} of the ${many} built from it ${are(different, 'changes', 'change')}.`
  return [rest, filesWords(files), 'Nothing is live yet.']
    .filter(Boolean)
    .join(' ')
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
