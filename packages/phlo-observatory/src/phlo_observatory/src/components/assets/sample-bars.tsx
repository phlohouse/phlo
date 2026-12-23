/** Draws a few rows as bars: one for each row, as long as its number. */
import { cellText, isNumber, typeWords } from '@/lib/table-facts'
import type { AssetPreview } from '@/lib/data/api/assets'

type Column = AssetPreview['columns'][number]
type Rows = AssetPreview['rows']

export type BarColumns = { name: Column; value: Column }

const amount = (value: unknown) =>
  value === null || value === '' ? Number.NaN : Number(value)

/** The column that names each row and the number to draw, when the rows have both. */
export function barColumns(
  columns: Array<Column>,
  rows: Rows,
): BarColumns | null {
  if (rows.length < 2) return null
  const different = (column: Column) =>
    new Set(rows.map((row) => cellText(row[column.name]))).size === rows.length
  const name = columns.find(
    (column) =>
      ['Text', 'Date', 'Date and time'].includes(typeWords(column.type)) &&
      different(column),
  )
  const value = columns.filter(
    (column) =>
      isNumber(column.type) &&
      !/(^|_)(id|key|code|year|month|day)$/i.test(column.name) &&
      rows.every((row) => amount(row[column.name]) >= 0),
  )
  // An amount says more than a count, and both say more than the first number there is.
  const best =
    value.find((column) => typeWords(column.type) === 'Number') ?? value[0]
  return name && best ? { name, value: best } : null
}

export function SampleBars({
  columns: { name, value },
  rows,
}: {
  columns: BarColumns
  rows: Rows
}) {
  const most = Math.max(...rows.map((row) => amount(row[value.name])), 0)
  return (
    <figure className="m-0 border-t border-line pt-3">
      <figcaption className="pb-2.5 text-[12.5px] text-muted-foreground">
        <span className="font-mono">{value.name}</span> for each{' '}
        <span className="font-mono">{name.name}</span>
      </figcaption>
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {rows.map((row, index) => {
          const size = amount(row[value.name])
          return (
            <li
              key={index}
              className="grid grid-cols-[minmax(80px,180px)_minmax(0,1fr)_auto] items-center gap-3 text-[13px]"
            >
              <span className="truncate" title={cellText(row[name.name])}>
                {cellText(row[name.name])}
              </span>
              <span aria-hidden className="h-4 rounded-[3px] bg-soft">
                <span
                  className="block h-full rounded-[3px] bg-primary"
                  style={{ width: `${most ? (size / most) * 100 : 0}%` }}
                />
              </span>
              <span className="min-w-16 text-right font-mono text-[12.5px]">
                {size.toLocaleString('en-GB')}
              </span>
            </li>
          )
        })}
      </ul>
    </figure>
  )
}
