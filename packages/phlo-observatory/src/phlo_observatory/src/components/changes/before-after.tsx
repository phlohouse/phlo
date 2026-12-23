/** Shows rows that a try made different: what each said before, and what it would say. */
import * as React from 'react'
import { ArrowRightIcon } from 'lucide-react'
import { getTriedRows } from '@/lib/data/api/changes'
import { tableOf, tableWords } from '@/lib/changes'
import { cellText } from '@/lib/table-facts'
import { counted, errorWords, number } from '@/lib/words'
import { Panel } from '@/components/activity/panel'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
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
  all > shown ? `The first ${number(shown)} of ${number(all)}` : null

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
    <div className="border-t border-line">
      <div className="flex items-baseline gap-2.5 px-[18px] pt-3 pb-1">
        <Heading level={4} size="small">
          {title}
        </Heading>
        <span className="text-[12.5px] text-muted-foreground">
          {some(shown.length, all)}
        </span>
      </div>
      <DataTable label={title} frameless rows={shown} columns={columns} />
    </div>
  )
}

function Rows({ rows, table }: { rows: TriedRows; table: TriedTable }) {
  const { changed, removed, added, note } = rows
  if (!changed.length && !removed.length && !added.length)
    return (
      <Said className="px-[18px] pb-4">
        {note ?? 'Its rows can’t be shown one by one.'}
      </Said>
    )
  return (
    <>
      <Part
        title={`${counted(table.changed ?? changed.length, 'row')} that change`}
        shown={changed}
        all={table.changed ?? changed.length}
        columns={changedColumns(changed)}
      />
      <Part
        title={`${counted(table.removed, 'row')} that leave`}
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
        all={table.added}
        columns={plainColumns(added)}
      />
      {note ? <Said className="px-[18px] py-3">{note}</Said> : null}
    </>
  )
}

export function BeforeAfter({
  env,
  change,
  name,
  tables,
  picked,
  onPick,
}: {
  env: Env
  change: string
  /** The try. */
  name: string
  /** The ones that came out different. */
  tables: Array<TriedTable>
  picked: TriedTable
  onPick: (table: string) => void
}) {
  const [answer, setAnswer] = React.useState<{
    table: string
    rows: TriedRows | null
    error: string | null
  } | null>(null)
  const { table } = picked
  React.useEffect(() => {
    let wanted = true
    getTriedRows({ data: { env, id: change, name, table } }).then(
      (rows) => wanted && setAnswer({ table, rows, error: null }),
      (reason) =>
        wanted && setAnswer({ table, rows: null, error: errorWords(reason) }),
    )
    return () => {
      wanted = false
    }
  }, [env, change, name, table])
  const now = answer?.table === table ? answer : null
  return (
    <Panel aria-label="Before and after" className="shrink-0 overflow-hidden">
      <div className="flex min-h-12 flex-wrap items-center gap-x-3 gap-y-2 px-[18px] py-2">
        <Heading level={3}>Before and after</Heading>
        <span className="text-[13px] text-muted-foreground">
          {tableWords(picked)}
        </span>
        {tables.length > 1 ? (
          <Select
            aria-label="Table"
            size="sm"
            value={table}
            onValueChange={onPick}
            options={tables.map((each) => ({
              value: each.table,
              label: tableOf(each.table),
            }))}
            className="ml-auto w-60 font-mono"
          />
        ) : (
          <span className="ml-auto font-mono text-[12.5px] text-text-2">
            {tableOf(table)}
          </span>
        )}
      </div>
      {!now ? (
        <Said className="px-[18px] pb-4">Reading the rows…</Said>
      ) : now.rows ? (
        <Rows rows={now.rows} table={picked} />
      ) : (
        <Said tone="bad" className="px-[18px] pb-4">
          {now.error}
        </Said>
      )}
    </Panel>
  )
}
