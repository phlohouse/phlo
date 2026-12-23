/** Shows a table's rows, finds the ones with some text in them, and draws them as bars. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { EyeOffIcon } from 'lucide-react'
import { getAssetPreview } from '@/lib/data/api/assets'
import {
  cellText,
  hiddenWords,
  isBookkeeping,
  isNumber,
  typeWords,
} from '@/lib/table-facts'
import { cn } from '@/lib/utils'
import { counted } from '@/lib/words'
import { DataTableCommandFilterMenu } from '@/components/assets/asset-data-filter'
import { SampleBars, barColumns } from '@/components/assets/sample-bars'
import { SearchBox } from '@/components/activity/search-box'
import { Button, buttonVariants } from '@/components/ui/button'
import type { HiddenColumns } from '@/lib/table-facts'
import type {
  ApiAssetDetail,
  AssetPreview,
  PreviewFilter,
} from '@/lib/data/api/assets'
import type { Env } from '@/lib/data/types'

type Column = AssetPreview['columns'][number]
type Row = AssetPreview['rows'][number]

function Cell({ value, masked }: { value: unknown; masked: boolean }) {
  if (masked && (value === null || value === undefined))
    return (
      <span className="inline-flex items-center gap-1.5 text-muted-foreground">
        <EyeOffIcon className="size-3.5" aria-hidden /> Hidden
      </span>
    )
  if (value === null || value === undefined)
    return <span className="text-faint">empty</span>
  return cellText(value)
}

export function RowsGrid({
  label,
  columns,
  rows,
  hidden,
  numbered = false,
}: {
  label: string
  columns: Array<Column>
  rows: Array<Row>
  hidden: HiddenColumns | null
  numbered?: boolean
}) {
  return (
    <div
      tabIndex={0}
      role="region"
      aria-label={`${label}. Scroll sideways for all columns.`}
      className="overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
    >
      <table
        className="w-full min-w-max border-collapse text-[13px]"
        aria-label={label}
      >
        <thead>
          <tr>
            {numbered ? (
              <th className="h-[34px] w-10 border-b border-line pr-3 text-right text-xs font-normal text-muted-foreground">
                <span className="sr-only">Row</span>
              </th>
            ) : null}
            {columns.map((column) => (
              <th
                key={column.name}
                title={`${typeWords(column.type)} (${column.type ?? 'type not known'})`}
                className={cn(
                  'h-[34px] border-b border-line pr-6 text-left text-xs font-normal whitespace-nowrap text-muted-foreground last:pr-1',
                  isNumber(column.type) && 'text-right',
                )}
              >
                {column.name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index} className="hover:bg-soft">
              {numbered ? (
                <td className="h-[34px] border-b border-line-soft pr-3 text-right font-mono text-xs text-faint">
                  {index + 1}
                </td>
              ) : null}
              {columns.map((column) => (
                <td
                  key={column.name}
                  title={cellText(row[column.name])}
                  className={cn(
                    'h-[34px] max-w-[320px] truncate border-b border-line-soft pr-6 whitespace-nowrap last:pr-1',
                    isNumber(column.type) &&
                      'text-right font-mono text-[12.5px]',
                  )}
                >
                  <Cell
                    value={row[column.name]}
                    masked={
                      hidden?.masks.has(column.name.toLowerCase()) ?? false
                    }
                  />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function HiddenNotice({ hidden }: { hidden: HiddenColumns }) {
  return (
    <p className="m-0 flex items-center gap-2.5 rounded-[10px] border border-branch-line bg-branch-soft px-3.5 py-2.5 text-[13px]">
      <EyeOffIcon className="size-4 shrink-0" aria-hidden />
      {hiddenWords(hidden)}
    </p>
  )
}

/** The first rows, or those that someone looked for. Only the last answer asked for is shown. */
function useRows(env: Env, id: string, first: AssetPreview) {
  const [data, setData] = React.useState(first)
  const [pending, setPending] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const asked = React.useRef(0)
  React.useEffect(() => setData(first), [first])
  React.useEffect(
    () => () => {
      asked.current += 1
    },
    [],
  )
  async function read(options: {
    limit: number
    find?: string
    filters?: Array<PreviewFilter>
  }) {
    const turn = ++asked.current
    setPending(true)
    setError(null)
    try {
      const found = await getAssetPreview({ data: { env, id, ...options } })
      if (turn !== asked.current) return false
      setData(found)
      return true
    } catch (caught) {
      if (turn === asked.current)
        setError(
          caught instanceof Error ? caught.message : 'It could not be read.',
        )
      return false
    } finally {
      if (turn === asked.current) setPending(false)
    }
  }
  return { data, pending, error, setError, read }
}

const sampleSize = 10

/** A few rows on a table's first page. */
export function SampleRows({
  env,
  asset,
  first,
  hidden,
}: {
  env: Env
  asset: ApiAssetDetail
  first: AssetPreview
  hidden: HiddenColumns | null
}) {
  const [find, setFind] = React.useState('')
  const [bars, setBars] = React.useState(false)
  const { data, pending, error, read } = useRows(env, asset.id, first)
  const columns = data.columns.filter((column) => !isBookkeeping(column))
  const shown = columns.length ? columns : data.columns
  const left = data.columns.length - shown.length
  const drawn = barColumns(shown, data.rows)
  const all = asset.row_count
  return (
    <section aria-label="What’s in it" aria-busy={pending}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 pb-1.5">
        <h2 className="m-0 text-sm font-medium">What’s in it</h2>
        <span className="text-[12.5px] text-muted-foreground">
          {find
            ? `${data.has_more ? 'The first ' : ''}${counted(data.rows.length, 'row')} with “${find}”`
            : all == null
              ? `The first ${counted(data.rows.length, 'row')}`
              : data.rows.length < all
                ? `The first ${data.rows.length} of ${counted(all, 'row')}`
                : counted(all, 'row')}
        </span>
        <SearchBox
          value={find}
          placeholder="Find a row"
          className="ml-auto w-[180px]"
          onChange={(text) => {
            setFind(text)
            void read({ limit: sampleSize, find: text })
          }}
        />
        {drawn ? (
          <Button variant="link" onClick={() => setBars((on) => !on)}>
            {bars ? 'See the rows' : 'See as a chart'}
          </Button>
        ) : null}
      </div>
      {error ? (
        <p role="alert" className="m-0 py-2 text-[13px] text-bad-text">
          {error}
        </p>
      ) : null}
      {!data.rows.length ? (
        <p className="m-0 border-t border-line py-4 text-[13px] text-text-3">
          {find ? `No row has “${find}” in it.` : 'The table is empty.'}
        </p>
      ) : bars && drawn ? (
        <SampleBars columns={drawn} rows={data.rows} />
      ) : (
        <RowsGrid
          label={`Some rows of ${asset.id}`}
          columns={shown}
          rows={data.rows}
          hidden={hidden}
        />
      )}
      <p className="m-0 pt-2.5 text-[12.5px] text-muted-foreground">
        {left
          ? `${counted(left, 'more column')} that phlo and its tools keep for themselves. `
          : null}
        <Link
          to="/assets/$assetId"
          params={{ assetId: asset.id }}
          search={{ env, tab: 'data' }}
        >
          See more rows
        </Link>
      </p>
    </section>
  )
}

const pageSize = 100

/** The Data tab: more rows, with a condition for each column. */
export function DataTab({
  asset,
  first,
  hidden,
}: {
  asset: ApiAssetDetail
  first: AssetPreview
  hidden: HiddenColumns | null
}) {
  const [filters, setFilters] = React.useState<Array<PreviewFilter>>([])
  const [find, setFind] = React.useState('')
  const [open, setOpen] = React.useState(false)
  const { data, pending, error, setError, read } = useRows(
    first.env,
    asset.id,
    first,
  )
  const columns = [
    ...data.columns.filter((column) => !isBookkeeping(column)),
    ...data.columns.filter(isBookkeeping),
  ]
  return (
    <div
      className="flex min-h-0 flex-col gap-4 px-4 py-5 lg:px-8"
      aria-busy={pending}
    >
      {hidden ? <HiddenNotice hidden={hidden} /> : null}
      <div className="flex flex-wrap items-center gap-2">
        <SearchBox
          value={find}
          placeholder="Find a row"
          className="w-full sm:w-[260px]"
          onChange={(text) => {
            setFind(text)
            void read({ limit: pageSize, find: text, filters })
          }}
        />
        <DataTableCommandFilterMenu
          columns={data.columns}
          filters={filters}
          pending={pending}
          errorMessage={error}
          onApply={async (next) => {
            const done = await read({ limit: pageSize, find, filters: next })
            if (done) setFilters(next)
            return done
          }}
          onValidationError={() => setError('Enter a valid value.')}
          onOpenChange={setOpen}
        />
        <span role="status" className="text-[12.5px] text-muted-foreground">
          {data.has_more ? 'The first ' : ''}
          {counted(data.rows.length, 'row')}
          {find || filters.length
            ? ' that match'
            : asset.row_count != null && data.has_more
              ? ` of ${asset.row_count.toLocaleString('en-GB')}`
              : ''}
        </span>
        <Link
          to="/query"
          search={() => ({ env: data.env, sql: data.sql })}
          className={cn(buttonVariants({ variant: 'outline' }), 'sm:ml-auto')}
        >
          Open as a query
        </Link>
      </div>
      {error && !open ? (
        <p role="alert" className="m-0 text-[13px] text-bad-text">
          {error} These are the rows from before.
        </p>
      ) : null}
      {data.rows.length ? (
        <RowsGrid
          label={`Rows of ${asset.id}`}
          columns={columns}
          rows={data.rows}
          hidden={hidden}
          numbered
        />
      ) : (
        <p className="m-0 border-t border-line py-4 text-[13px] text-text-3">
          {find || filters.length
            ? 'No row is like that.'
            : 'The table is empty.'}
        </p>
      )}
    </div>
  )
}
