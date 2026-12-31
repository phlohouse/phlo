/** The table of Observatory for thousands of rows: only the ones in view are drawn. */
import * as React from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import {
  NoRows,
  TableCell,
  TableColumns,
  TableHead,
  leastWidth,
} from '@/components/ui/table'
import { cn } from '@/lib/utils'
import type { Column } from '@/components/ui/table'

type RowOptions = {
  count: number
  getItemKey: (index: number) => React.Key
  estimateSize: () => number
  overscan: number
}

const Space = ({ height, span }: { height: number; span: number }) =>
  height > 0 ? (
    <tbody aria-hidden="true">
      <tr>
        <td colSpan={span} style={{ height, padding: 0 }} />
      </tr>
    </tbody>
  ) : null

export function VirtualTable<TRow>({
  label,
  columns,
  rows,
  options,
  detail,
  onEnd,
  empty,
  fills = false,
}: {
  label: string
  columns: ReadonlyArray<Column<TRow>>
  rows: ReadonlyArray<TRow>
  options: RowOptions
  /** Opens below its row, over the whole width. */
  detail?: (row: TRow, index: number) => React.ReactNode
  /** Asks for more rows, once the last one is in view. Leave it out when there are none. */
  onEnd?: () => Promise<unknown>
  empty: React.ReactNode
  /** Takes the height that the page has left, instead of a part of the window. */
  fills?: boolean
}) {
  const scrollRef = React.useRef<HTMLDivElement>(null)
  const virtualizer = useVirtualizer({
    ...options,
    getScrollElement: () => scrollRef.current,
  })
  const visible = virtualizer.getVirtualItems()
  const last = visible.at(-1)
  const lastIndex = last?.index
  React.useEffect(() => {
    if (
      onEnd &&
      (rows.length === 0 ||
        (lastIndex !== undefined && lastIndex >= rows.length - 1))
    )
      void onEnd()
  }, [onEnd, rows.length, lastIndex])
  return (
    <div
      className={cn(
        'min-w-0 overflow-hidden rounded-xl border border-border-card bg-card',
        fills && 'flex min-h-60 flex-1 flex-col',
      )}
    >
      <div
        ref={scrollRef}
        role="region"
        aria-label={`${label}. Scroll for more rows and all columns.`}
        tabIndex={0}
        className={cn(
          'overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring',
          fills ? 'min-h-0 flex-1' : 'max-h-[min(60vh,640px)]',
        )}
      >
        <table
          aria-label={label}
          className="w-full table-fixed border-separate border-spacing-0"
          style={{ minWidth: leastWidth(columns) }}
        >
          <TableColumns columns={columns} />
          <TableHead columns={columns} sticks />
          <Space height={visible[0]?.start ?? 0} span={columns.length} />
          {visible.map(({ key, index }) => {
            const more = detail?.(rows[index], index)
            return (
              <tbody
                key={key}
                data-index={index}
                ref={virtualizer.measureElement}
              >
                <tr className={cn('relative hover:bg-soft', more && 'bg-soft')}>
                  {columns.map((column) => (
                    <TableCell
                      key={column.key}
                      column={column}
                      row={rows[index]}
                      index={index}
                    />
                  ))}
                </tr>
                {more ? (
                  <tr>
                    <td
                      colSpan={columns.length}
                      className="border-b border-line-soft bg-sunken px-3 py-2"
                    >
                      {more}
                    </td>
                  </tr>
                ) : null}
              </tbody>
            )
          })}
          <Space
            height={last ? virtualizer.getTotalSize() - last.end : 0}
            span={columns.length}
          />
          {rows.length ? null : <NoRows span={columns.length}>{empty}</NoRows>}
        </table>
      </div>
    </div>
  )
}
