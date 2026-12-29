/** Shows rows that a try made different: what each said before, and what it would say. */
import { ArrowRightIcon } from 'lucide-react'
import { getTriedRows } from '@/lib/data/api/changes'
import { cellText } from '@/lib/table-facts'
import { useRead } from '@/lib/use-read'
import { are, counted, number } from '@/lib/words'
import { Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import type { Column } from '@/components/ui/table'
import type { TriedRows, TriedTable } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

type ChangedRow = TriedRows['changed'][number]
type Row = TriedRows['added'][number]

const amount = (value: unknown) => {
  if (typeof value === 'number') return value
  return typeof value === 'string' && /^-?\d+(\.\d+)?$/.test(value)
    ? Number(value)
    : null
}

/** How much a value went up or down, or null where it isn't an amount. */
export function difference([before, after]: Array<unknown>) {
  const [a, b] = [amount(before), amount(after)]
  return a === null || b === null ? null : Number((b - a).toPrecision(12))
}

const signed = (value: number) => `${value > 0 ? '+' : ''}${number(value)}`

function changedColumns(rows: Array<ChangedRow>): Array<Column<ChangedRow>> {
  const keys = [...new Set(rows.flatMap((row) => Object.keys(row.key)))]
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row.changes)))]
  // One amount per row reads best with its difference beside it.
  const only = columns.length === 1 ? columns[0] : null
  return [
    ...keys.map((name): Column<ChangedRow> => ({
      key: `key:${name}`,
      head: name,
      kind: 'code',
      heads: true,
      title: (row) => cellText(row.key[name]),
      cell: (row) => cellText(row.key[name]),
    })),
    ...columns.map((name): Column<ChangedRow> => ({
      key: name,
      head: name,
      kind: 'code',
      cell: (row) => {
        const values = Object.hasOwn(row.changes, name)
          ? row.changes[name]
          : null
        return values ? (
          <span className="inline-flex max-w-full items-center gap-1.5">
            <span className="truncate text-muted-foreground">
              {cellText(values[0]) || 'empty'}
            </span>
            <ArrowRightIcon
              aria-label="becomes"
              className="size-3 shrink-0 text-faint"
            />
            <span className="truncate">{cellText(values[1]) || 'empty'}</span>
          </span>
        ) : (
          <span className="text-faint">the same</span>
        )
      },
    })),
    ...(only && rows.some((row) => difference(row.changes[only]) !== null)
      ? [
          {
            key: 'difference',
            head: 'Difference',
            kind: 'number' as const,
            cell: (row: ChangedRow) => {
              const by = difference(row.changes[only])
              return by === null ? '' : signed(by)
            },
          },
        ]
      : []),
  ]
}

const plainColumns = (rows: Array<Row>): Array<Column<Row>> =>
  Object.keys(rows[0] ?? {}).map((name) => ({
    key: name,
    head: name,
    kind: rows.every((row) => amount(row[name]) !== null) ? 'number' : 'text',
    title: (row) => cellText(row[name]),
    cell: (row) =>
      cellText(row[name]) || <span className="text-faint">empty</span>,
  }))

/** "The first 50 of 1,926", when not all of them are shown. */
const some = (shown: number, all: number) =>
  all > shown ? `The first ${number(shown)} of ${number(all)}` : undefined

function Part<TRow>({
  title,
  shown,
  all,
  columns,
}: {
  title: string
  shown: Array<TRow>
  all: number
  columns: Array<Column<TRow>>
}) {
  if (!shown.length) return null
  return (
    <Block title={title} aside={some(shown.length, all)} flush>
      <DataTable label={title} frameless rows={shown} columns={columns} />
    </Block>
  )
}

function Rows({ rows, table }: { rows: TriedRows; table: TriedTable }) {
  const { changed, removed, added, note } = rows
  if (!changed.length && !removed.length && !added.length)
    return (
      <Said className="px-3 py-2">
        {note ?? 'Its rows can’t be shown one by one.'}
      </Said>
    )
  return (
    <>
      <Part
        title={`${counted(table.changed ?? changed.length, 'row')} ${are(table.changed ?? changed.length, 'changes', 'change')}`}
        shown={changed}
        all={table.changed ?? changed.length}
        columns={changedColumns(changed)}
      />
      <Part
        title={`${counted(table.removed, 'row')} ${are(table.removed, 'leaves', 'leave')}`}
        shown={removed}
        all={table.removed}
        columns={plainColumns(removed)}
      />
      <Part
        title={
          table.rows_before === null
            ? 'What it would hold'
            : counted(table.added, 'new row')
        }
        shown={added}
        all={
          table.rows_before === null
            ? (table.rows_after ?? added.length)
            : table.added
        }
        columns={plainColumns(added)}
      />
      {note ? <Said className="px-3 py-2">{note}</Said> : null}
    </>
  )
}

/** The rows of one table that a try made different. */
export function BeforeAfter({
  env,
  change,
  name,
  table: tried,
}: {
  env: Env
  change: string
  /** The try. */
  name: string
  table: TriedTable
}) {
  const { table } = tried
  const { value, error } = useRead(
    ['tried-rows', env, change, name, table],
    () => getTriedRows({ data: { env, id: change, name, table } }),
  )
  if (tried.same) return null
  return value ? (
    <Rows rows={value} table={tried} />
  ) : (
    <Said tone={error ? 'bad' : 'quiet'} className="px-3 py-2">
      {error ?? 'Reading the rows…'}
    </Said>
  )
}
