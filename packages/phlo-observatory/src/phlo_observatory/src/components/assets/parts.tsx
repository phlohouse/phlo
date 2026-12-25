/** The parts that say how a table is doing, for its own page and for the pane beside the list. */
import { Link } from '@tanstack/react-router'
import {
  getAssetChecks,
  getAssetPreview,
  getTableAccess,
} from '@/lib/data/api/assets'
import { getFileTables } from '@/lib/data/api/file-tables'
import { getTableMap } from '@/lib/data/api/tables'
import { loadMarks, loadsWords, unusualWords } from '@/lib/marks'
import {
  cellText,
  checksOf,
  isBookkeeping,
  outcomeWords,
  typeWords,
} from '@/lib/table-facts'
import { updatedWords } from '@/lib/table-words'
import { clock, moment } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { cn } from '@/lib/utils'
import { counted, number, tableName } from '@/lib/words'
import { Dot, KindMark } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { ColumnBars, Marks, PLACES } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Line, Lines } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Column as TableColumn } from '@/components/ui/table'
import type {
  ApiAssetDetail,
  AssetChecks,
  AssetPreview,
} from '@/lib/data/api/assets'
import type { ListedTable, MapTable, TableMap } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

/** What is read about a table after the page is there. */
export function useTableParts(env: Env, asset: ApiAssetDetail, rows: number) {
  const { id, relation } = asset
  return {
    checks: useRead(['checks', env, id], () =>
      getAssetChecks({ data: { id, env } }),
    ),
    map: useRead(['map', env, id], () =>
      getTableMap({ data: { env, table: id, back: 1 } }),
    ),
    rows: useRead(
      ['rows', env, id, rows],
      () => getAssetPreview({ data: { id, env, limit: rows } }),
      relation !== null,
    ),
    access: useRead(
      ['access', env, relation],
      () => getTableAccess({ data: { env, relation: relation ?? '' } }),
      relation !== null,
    ),
    /** The name its files go by. Only a table made from files has one. */
    files: useRead(['files', env, id], () =>
      getFileTables({ data: { env } }).then(
        ({ items }) =>
          items.find((item) => item.asset_id === id)?.table ?? null,
      ),
    ),
  }
}
export type TableParts = ReturnType<typeof useTableParts>

export function LoadMarks({
  table,
  zone,
  now,
}: {
  table: Pick<ListedTable, 'loads' | 'asset_id' | 'kind'>
  zone: string
  now: string
}) {
  return (
    <Marks
      label={`Last loads of ${tableName(table.asset_id)}: ${loadsWords(table.loads, zone, now, table.kind)}`}
      marks={loadMarks(table.loads, zone, now)}
    />
  )
}

/** A bar for each of the last loads, as tall as the rows it wrote, or as the table had after it. */
export function RowsByLoad({
  table,
  zone,
  now,
}: {
  table: ListedTable
  zone: string
  now: string
}) {
  const { loads } = table
  const words = loadsWords(loads, zone, now)
  const newest = loads.at(-1)
  if (loads.every(({ rows, rows_after }) => (rows ?? rows_after) === null))
    return (
      <div className="flex flex-col gap-2 pt-1">
        <LoadMarks table={table} zone={zone} now={now} />
        <Said>
          {words}
          {loads.length ? ' How many rows each wrote isn’t recorded.' : ''}
        </Said>
      </div>
    )
  const bars = loads.map((load) => {
    const { state, at, rows, rows_after: after } = load
    const when = moment(at, zone, now)
    if (state === 'failed') return { value: 0, bad: 1, says: `${when}: failed` }
    const had =
      rows !== null
        ? `${counted(rows, 'row')} written`
        : after !== null
          ? `${counted(after, 'row')} in the table after it`
          : 'rows not recorded'
    return {
      value: rows ?? after ?? 0,
      says: `${when}: ${had}${load.unusual ? ', which is unusual' : ''}`,
    }
  })
  // As many places as marks, so that a table's first loads aren't giant blocks.
  const before = Math.max(0, PLACES - loads.length)
  const places = before + loads.length
  // A label needs the width of four of them on a phone.
  const every = Math.max(4, Math.ceil(loads.length / 6))
  return (
    <div className="flex flex-col gap-1.5 pt-1">
      <ColumnBars
        label={`Rows of the last ${counted(loads.length, 'load')}. ${words}`}
        bars={[
          ...Array.from({ length: before }, () => ({ value: 0, says: '' })),
          ...bars,
        ]}
        ticks={loads.flatMap(({ at }, index) =>
          index % every
            ? []
            : [{ at: (before + index) / places, label: clock(at, zone) }],
        )}
      />
      <Said>{words}</Said>
      {newest && unusualWords(newest) ? (
        <Said tone="warn">The newest load worked{unusualWords(newest)}.</Said>
      ) : null}
    </div>
  )
}

/** The checks, with those that need someone first. */
export function CheckLines({
  checks,
  most,
  lined,
  onAll,
}: {
  checks: AssetChecks
  most?: number
  lined?: boolean
  onAll: () => void
}) {
  const all = checksOf(checks)
  if (!all.length)
    return (
      <Said className={cn(lined && 'px-3 py-1.5')}>
        None yet. A check is something that should always be true, such as
        “every row has an id”.
      </Said>
    )
  const wrong = all.filter(({ outcome }) => outcome !== 'passed')
  const ordered = [...wrong, ...all.filter((check) => !wrong.includes(check))]
  const shown = ordered.slice(0, most ?? ordered.length)
  return (
    <Lines label="Checks" lined={lined}>
      {shown.map((check) => {
        const failed = check.outcome === 'failed'
        return (
          <Line
            key={check.name}
            mark={<Dot tone={outcomeWords[check.outcome].tone} />}
            aside={
              failed && check.wrong
                ? `${counted(check.wrong, 'row')} wrong`
                : check.outcome === 'passed'
                  ? null
                  : outcomeWords[check.outcome].words
            }
          >
            <span title={check.words} className={cn(failed && 'text-bad-text')}>
              {check.words}
            </span>
          </Line>
        )
      })}
      {ordered.length > shown.length ? (
        <li>
          <Button variant="link" onClick={onAll}>
            {number(ordered.length - shown.length)} more
          </Button>
        </li>
      ) : null}
    </Lines>
  )
}

const behind = (table: MapTable) =>
  table.state === 'stopped' || table.state === 'late'

/** The tables one step away, with how each is doing. */
export function NearLines({
  label,
  step,
  map,
  env,
  zone,
  none,
  lined,
  onOpen,
}: {
  label: string
  step: TableMap['direct'] | undefined
  map: TableMap
  env: Env
  zone: string
  /** Said when there are none. */
  none: string
  lined?: boolean
  /** Shows a table without leaving the page. */
  onOpen?: (id: string) => void
}) {
  const tables = step?.tables ?? []
  if (!tables.length && !step?.groups.length)
    return <Said className={cn(lined && 'px-3 py-1.5')}>{none}</Said>
  return (
    <Lines label={label} lined={lined}>
      {tables.map((table) => {
        const name = tableName(table.asset_id)
        return (
          <Line
            key={table.asset_id}
            mark={<KindMark kind={table.kind} layer={table.layer} />}
            aside={
              <span className={cn(behind(table) && 'text-bad-text')}>
                {table.state
                  ? updatedWords(
                      { ...table, state: table.state },
                      zone,
                      map.observed_at,
                    )
                  : 'From outside'}
              </span>
            }
          >
            {!table.inside ? (
              name
            ) : onOpen ? (
              <Button
                variant="link"
                onClick={() => onOpen(table.asset_id)}
                title={table.asset_id}
                className="max-w-full font-mono text-[12.5px] text-foreground"
              >
                <span className="truncate">{name}</span>
              </Button>
            ) : (
              <Link
                to="/assets/$assetId"
                params={{ assetId: table.asset_id }}
                search={{ env }}
                title={table.asset_id}
                className="font-mono text-[12.5px] text-foreground hover:text-link"
              >
                {name}
              </Link>
            )}
          </Line>
        )
      })}
      {step?.groups.map((group) => (
        <Line key={group.id}>
          <Link
            to="/map"
            search={{ env, table: map.centre.asset_id }}
            title={group.names.join(', ')}
          >
            {group.kind === 'reports'
              ? counted(group.count, 'report')
              : counted(group.count, 'more table', 'more tables')}
          </Link>
        </Line>
      ))}
    </Lines>
  )
}

/** How many tables, reports and other things are one step away. */
export const nearCount = (step: TableMap['direct'] | undefined) =>
  step
    ? step.tables.length +
      step.groups.reduce((sum, group) => sum + group.count, 0)
    : 0

type Column = ApiAssetDetail['columns'][number]

const example = (rows: AssetPreview | null, name: string) => {
  const found = rows?.rows.find((row) => row[name] != null)
  return found ? cellText(found[name]) : ''
}

/** What each column holds, with an example of it. */
export function ColumnTable({
  asset,
  rows,
  picked,
  onPick,
}: {
  asset: ApiAssetDetail
  rows: AssetPreview | null
  picked?: string
  /** Opens a column beside the list. */
  onPick?: (name: string) => void
}) {
  const own = asset.columns.filter((column) => !isBookkeeping(column))
  const columns: Array<TableColumn<Column>> = [
    {
      key: 'name',
      head: 'Name',
      kind: 'code',
      width: '34%',
      title: (column) => column.name,
      cell: (column) =>
        onPick ? (
          <RowButton
            aria-current={picked === column.name ? 'true' : undefined}
            onClick={() => onPick(column.name)}
            className="font-mono"
          >
            {column.name}
          </RowButton>
        ) : (
          column.name
        ),
    },
    {
      key: 'type',
      head: 'What it holds',
      width: '112px',
      title: (column) => column.type ?? undefined,
      className: 'text-text-3',
      cell: (column) => typeWords(column.type),
    },
    asset.columns.some((column) => column.description)
      ? {
          key: 'about',
          head: 'What it is',
          title: (column) => column.description ?? undefined,
          cell: (column) => column.description ?? '',
        }
      : {
          key: 'example',
          head: 'Example',
          kind: 'code',
          title: (column) => example(rows, column.name),
          cell: (column) => example(rows, column.name),
        },
  ]
  return (
    <DataTable
      label="Columns"
      frameless
      rows={own.length ? own : asset.columns}
      rowKey={(column) => column.name}
      isSelected={(column) => column.name === picked}
      columns={columns}
      empty="Its columns show up here once it has loaded."
    />
  )
}
