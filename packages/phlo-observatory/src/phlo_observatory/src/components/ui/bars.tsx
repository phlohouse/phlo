/** The answer to a question as bars, the longest first or in the order of time. */
import { dateWords } from '@/lib/file-tables'
import { cn } from '@/lib/utils'

export function Bars({
  label,
  rows,
  name,
  value,
  strong = false,
  says = (size) => size.toLocaleString('en-GB', { maximumFractionDigits: 2 }),
}: {
  label: string
  rows: Array<Record<string, unknown>>
  name: string
  value: string
  /** Show the longest bar in colour. */
  strong?: boolean
  /** How a value is written beside its bar. */
  says?: (value: number) => string
}) {
  const sizes = rows.map((row) => Number(row[value] ?? 0))
  const most = Math.max(...sizes, 0)
  return (
    <ul
      aria-label={label}
      className="m-0 flex list-none flex-col gap-1 p-0 text-[13px]"
    >
      {rows.map((row, index) => {
        const size = sizes[index] ?? 0
        const said = dateWords(String(row[name] ?? 'Empty'))
        return (
          <li
            key={index}
            className="grid grid-cols-[minmax(56px,min(130px,35%))_minmax(0,1fr)_auto] items-center gap-3"
          >
            <span className="truncate" title={said}>
              {said}
            </span>
            <span aria-hidden className="h-3.5">
              <span
                className={cn(
                  'block h-full rounded-[3px]',
                  strong && size === most ? 'bg-primary' : 'bg-border-strong',
                )}
                style={{
                  width: `${most > 0 ? Math.max(0, size / most) * 100 : 0}%`,
                }}
              />
            </span>
            <span className="min-w-14 text-right font-mono text-[12.5px]">
              {says(size)}
            </span>
          </li>
        )
      })}
    </ul>
  )
}
