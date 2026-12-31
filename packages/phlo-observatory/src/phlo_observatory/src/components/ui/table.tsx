/** The one table of Observatory. Every page gives it columns and rows, and none draws its own. */
import { cn } from '@/lib/utils'
import type * as React from 'react'

export type Column<TRow> = {
  /** Unique in the table. */
  key: string
  head: React.ReactNode
  cell: (row: TRow, index: number) => React.ReactNode
  /** Numbers line up on the right, and code is set in the code font. */
  kind?: 'text' | 'number' | 'code'
  /** A fixed width. With one, the columns share the page's width and long text is cut. */
  width?: string
  /** Without a fixed width: how narrow it gets, in pixels, before the table scrolls sideways. */
  least?: number
  /** Lets long text take more lines instead of being cut. */
  wrap?: boolean
  /** Said when someone points at the heading. */
  hint?: string
  /** Said when someone points at the cell, for text that can be cut. */
  title?: (row: TRow) => string | undefined
  /** The column heads each row, for people who listen to the table. */
  heads?: boolean
  /** What a phone does with it in a table that stacks: leaves it out, or gives it its own line. */
  phone?: 'hide' | 'line'
  className?: string | false | ((row: TRow) => string | false | undefined)
}

export type Group<TRow> = {
  key: string
  title?: React.ReactNode
  rows: ReadonlyArray<TRow>
}

type Rows<TRow> =
  | { rows: ReadonlyArray<TRow>; groups?: undefined }
  | { rows?: undefined; groups: ReadonlyArray<Group<TRow>> }

type DataTableProps<TRow> = Rows<TRow> & {
  label: string
  /** A fixed name for checks in a browser, as `data-check`, whatever the label says. */
  check?: string
  columns: ReadonlyArray<Column<TRow>>
  rowKey?: (row: TRow, index: number) => React.Key
  /** The row that a panel beside the table is about. */
  isSelected?: (row: TRow) => boolean
  /** Said instead of rows. */
  empty?: React.ReactNode
  /** Below the rows and inside the frame, such as the page buttons. */
  footer?: React.ReactNode
  /** On a phone each row becomes a few lines, instead of a table to scroll sideways. */
  stacks?: boolean
  /** Fills a pane from edge to edge, and scrolls inside it. */
  fills?: boolean
  /** Sits in a panel that has a frame already. */
  frameless?: boolean
  className?: string
}

const edges = 'first:pl-3 last:pr-3'
const kinds = {
  text: 'font-normal',
  code: 'font-mono text-[12.5px] font-normal',
  number: 'font-mono text-[12.5px] font-normal tabular-nums',
}
const align = (kind: Column<never>['kind']) =>
  kind === 'number' ? 'text-right' : 'text-left'

/** For the one link of a row: the whole row follows it. */
export const rowLinkClass = 'text-foreground after:absolute after:inset-0'

/** The one button of a row, for a panel beside the table: the whole row presses it. */
export function RowButton({
  className,
  ...props
}: React.ComponentProps<'button'>) {
  return (
    <button
      type="button"
      className={cn(
        rowLinkClass,
        'max-w-full cursor-pointer truncate text-left',
        className,
      )}
      {...props}
    />
  )
}

const headClass =
  'h-6.5 border-b border-line px-2 align-middle text-xs font-normal whitespace-nowrap text-muted-foreground'
const cellClass =
  'h-9 border-b border-line-soft px-2 py-0.5 align-middle text-[13px] leading-[1.35] lg:h-6'

export function TableCell<TRow>({
  column,
  row,
  index,
  fixed = true,
  stacks = false,
}: {
  column: Column<TRow>
  row: TRow
  index: number
  /** The columns have fixed widths, so long text is cut there. */
  fixed?: boolean
  stacks?: boolean
}) {
  const Tag = column.heads ? 'th' : 'td'
  return (
    <Tag
      scope={column.heads ? 'row' : undefined}
      title={column.title?.(row)}
      className={cn(
        cellClass,
        edges,
        align(column.kind),
        kinds[column.kind ?? 'text'],
        column.wrap
          ? '[overflow-wrap:anywhere]'
          : cn('truncate', !fixed && 'max-w-[420px]'),
        stacks &&
          '@max-two/page:h-auto @max-two/page:border-0 @max-two/page:p-0 @max-two/page:text-left @max-two/page:first:pl-0 @max-two/page:last:pr-0',
        stacks && column.phone === 'hide' && '@max-two/page:hidden',
        stacks &&
          column.phone === 'line' &&
          '@max-two/page:order-last @max-two/page:w-full',
        typeof column.className === 'function'
          ? column.className(row)
          : column.className,
      )}
    >
      {column.cell(row, index)}
    </Tag>
  )
}

export function TableHead<TRow>({
  columns,
  sticks = false,
  stacks = false,
}: {
  columns: ReadonlyArray<Column<TRow>>
  /** Stays in view while the rows scroll. */
  sticks?: boolean
  stacks?: boolean
}) {
  return (
    <thead className={cn(stacks && '@max-two/page:sr-only')}>
      <tr>
        {columns.map((column) => (
          <th
            key={column.key}
            scope="col"
            title={column.hint}
            className={cn(
              headClass,
              edges,
              align(column.kind),
              sticks && 'sticky top-0 z-10 bg-card',
            )}
          >
            {column.head}
          </th>
        ))}
      </tr>
    </thead>
  )
}

const wide = 'px-3 text-[13px] font-normal text-muted-foreground'

/** The narrowest a table gets before it scrolls sideways: its set widths, and room for some words in each other column. */
export const leastWidth = <TRow,>(columns: ReadonlyArray<Column<TRow>>) =>
  columns.reduce(
    (total, { width, least = 150 }) =>
      total + (width?.endsWith('px') ? Number.parseInt(width, 10) : least),
    0,
  )

export function TableColumns<TRow>({
  columns,
}: {
  columns: ReadonlyArray<Column<TRow>>
}) {
  return (
    <colgroup>
      {columns.map((column) => (
        <col key={column.key} style={{ width: column.width }} />
      ))}
    </colgroup>
  )
}

function Body<TRow>({
  part,
  columns,
  rowKey,
  isSelected,
  fixed,
  stacks,
  closes,
}: {
  part: Group<TRow>
  columns: ReadonlyArray<Column<TRow>>
  rowKey: (row: TRow, index: number) => React.Key
  isSelected?: (row: TRow) => boolean
  fixed: boolean
  stacks: boolean
  /** The frame closes the table, so its last row needs no line of its own. */
  closes: boolean
}) {
  return (
    <tbody
      className={cn(
        stacks && '@max-two/page:block',
        closes && '[&>tr:last-child]:border-b-0 [&>tr:last-child>*]:border-b-0',
      )}
    >
      {part.title ? (
        <tr className={cn(stacks && '@max-two/page:block')}>
          <th
            colSpan={columns.length}
            scope="rowgroup"
            className={cn(
              wide,
              'border-b border-line-soft bg-sunken py-1 text-left text-xs',
              stacks && '@max-two/page:block',
            )}
          >
            {part.title}
          </th>
        </tr>
      ) : null}
      {part.rows.map((row, index) => (
        <tr
          key={rowKey(row, index)}
          data-row={rowKey(row, index)}
          className={cn(
            'relative',
            isSelected?.(row)
              ? 'bg-primary-soft [&>*:first-child]:shadow-[inset_2px_0_0_var(--primary)]'
              : 'hover:bg-soft',
            // On a small screen the list hides what was picked, so nothing is.
            stacks &&
              '@max-two/page:bg-transparent @max-two/page:[&>*:first-child]:shadow-none',
            stacks &&
              '@max-two/page:flex @max-two/page:flex-wrap @max-two/page:items-center @max-two/page:gap-x-3 @max-two/page:gap-y-1 @max-two/page:border-b @max-two/page:border-line-soft @max-two/page:px-4 @max-two/page:py-2.5',
          )}
        >
          {columns.map((column) => (
            <TableCell
              key={column.key}
              column={column}
              row={row}
              index={index}
              fixed={fixed}
              stacks={stacks}
            />
          ))}
        </tr>
      ))}
    </tbody>
  )
}

export function NoRows({
  span,
  stacks = false,
  children,
}: {
  span: number
  stacks?: boolean
  children: React.ReactNode
}) {
  return (
    <tbody className={cn(stacks && '@max-two/page:block')}>
      <tr className={cn(stacks && '@max-two/page:block')}>
        <td
          colSpan={span}
          className={cn(
            wide,
            'py-6 text-center',
            stacks && '@max-two/page:block',
          )}
        >
          {children}
        </td>
      </tr>
    </tbody>
  )
}

function Footer({ children }: { children?: React.ReactNode }) {
  return children ? (
    <div className="flex min-h-9 shrink-0 flex-wrap items-center gap-2 border-t border-line px-3 py-1 text-[12.5px] text-muted-foreground">
      {children}
    </div>
  ) : null
}

const frames = {
  card: 'shrink-0 overflow-hidden rounded-xl border border-border-card bg-card',
  fills: 'flex min-h-0 flex-1 flex-col',
  none: '',
}

export function DataTable<TRow>({
  label,
  check,
  columns,
  rows,
  groups,
  rowKey = (_, index) => index,
  isSelected,
  empty = 'Nothing here yet.',
  footer,
  stacks = false,
  fills = false,
  frameless = false,
  className,
}: DataTableProps<TRow>) {
  const parts: ReadonlyArray<Group<TRow>> = groups ?? [{ key: 'rows', rows }]
  // A closed group has no rows to show, and its title is how it opens.
  const none = parts.every((part) => !part.title && !part.rows.length)
  const fixed = columns.some((column) => column.width)
  const frame = fills ? 'fills' : frameless ? 'none' : 'card'
  return (
    <div className={cn('min-w-0', frames[frame], className)}>
      <div
        role="region"
        aria-label={`${label}. Scroll sideways for all columns.`}
        tabIndex={0}
        className={cn(
          'overflow-x-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring',
          fills && 'min-h-0 flex-1 overflow-y-auto',
        )}
      >
        <table
          aria-label={label}
          data-check={check}
          className={cn(
            'w-full border-separate border-spacing-0',
            fixed && 'min-w-(--least-width) table-fixed',
            stacks && '@max-two/page:block @max-two/page:min-w-0',
          )}
          style={
            {
              '--least-width': `${leastWidth(columns)}px`,
            } as React.CSSProperties
          }
        >
          {fixed ? <TableColumns columns={columns} /> : null}
          <TableHead columns={columns} sticks={fills} stacks={stacks} />
          {none ? (
            <NoRows span={columns.length} stacks={stacks}>
              {empty}
            </NoRows>
          ) : (
            parts.map((part, order) => (
              <Body
                key={part.key}
                part={part}
                columns={columns}
                rowKey={rowKey}
                isSelected={isSelected}
                fixed={fixed}
                stacks={stacks}
                closes={order === parts.length - 1 && !footer && !fills}
              />
            ))
          )}
        </table>
      </div>
      <Footer>{footer}</Footer>
    </div>
  )
}

/** The column that numbers the rows of a result. */
export const rowNumber = <TRow,>(first = 1): Column<TRow> => ({
  key: '#',
  head: <span className="sr-only">Row</span>,
  kind: 'number',
  cell: (_, index) => <span className="text-faint">{first + index}</span>,
})
