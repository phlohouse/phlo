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
import { DataTable, rowNumber } from '@/components/ui/table'
import { Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { IfPage } from '@/components/phlo/if-page'
import type { Column as TableColumn } from '@/components/ui/table'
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
  frameless = false,
}: {
  label: string
  columns: Array<Column>
  rows: Array<Row>
  hidden: HiddenColumns | null
  numbered?: boolean
  /** In a pane, which has edges already. */
  frameless?: boolean
}) {
  return (
    <DataTable
      label={label}
      frameless={frameless}
      rows={rows}
      columns={[
        ...(numbered ? [rowNumber<Row>()] : []),
        ...columns.map((column): TableColumn<Row> => ({
          key: column.name,
          head: column.name,
          hint: `${typeWords(column.type)} (${column.type ?? 'type not known'})`,
          kind: isNumber(column.type) ? 'number' : 'text',
          title: (row) => cellText(row[column.name]),
          cell: (row) => (
            <Cell
              value={row[column.name]}
              masked={hidden?.masks.has(column.name.toLowerCase()) ?? false}
            />
          ),
        })),
      ]}
    />
  )
}

export function HiddenNotice({ hidden }: { hidden: HiddenColumns }) {
  return (
    <p className="m-0 flex items-center gap-2.5 rounded-lg border border-branch-line bg-branch-soft px-3 py-1.5 text-[13px]">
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

/** Some of a table's rows, in a pane. */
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
  const drawn = barColumns(shown, data.rows)
  const all = asset.row_count
  return (
    <Block
      title="What’s in it"
      flush
      aside={
        <>
          <span aria-live="polite" className="hidden @lg:inline">
            {find
              ? `${data.has_more ? 'The first ' : ''}${counted(data.rows.length, 'row')} with “${find}”`
              : all == null
                ? `The first ${counted(data.rows.length, 'row')}`
                : data.rows.length < all
                  ? `The first ${data.rows.length} of ${counted(all, 'row')}`
                  : counted(all, 'row')}
          </span>
          {drawn ? (
            <Button variant="link" onClick={() => setBars((on) => !on)}>
              {bars ? 'Rows' : 'Chart'}
            </Button>
          ) : null}
          <SearchBox
            value={find}
            placeholder="Find a row"
            className="w-[150px] lg:h-6"
            onChange={(text) => {
              setFind(text)
              void read({ limit: Math.max(10, first.rows.length), find: text })
            }}
          />
        </>
      }
    >
      <div aria-busy={pending}>
        {error ? (
          <Said tone="bad" className="px-3 py-1.5">
            {error}
          </Said>
        ) : null}
        {!data.rows.length ? (
          <Said className="px-3 pb-2">
            {find ? `No row has “${find}” in it.` : 'The table is empty.'}
          </Said>
        ) : bars && drawn ? (
          <div className="px-3 pb-2">
            <SampleBars columns={drawn} rows={data.rows} />
          </div>
        ) : (
          <RowsGrid
            label={`Some rows of ${asset.id}`}
            columns={shown}
            rows={data.rows}
            hidden={hidden}
            frameless
          />
        )}
      </div>
    </Block>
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
      className="flex min-h-0 flex-col gap-4 px-3 py-3 @two/page:p-4"
      aria-busy={pending}
    >
      {hidden ? <HiddenNotice hidden={hidden} /> : null}
      <div className="flex flex-wrap items-center gap-2">
        <SearchBox
          value={find}
          placeholder="Find a row"
          className="w-full @min-[40rem]/page:w-[260px]"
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
        <Said as="span">
          {data.has_more ? 'The first ' : ''}
          {counted(data.rows.length, 'row')}
          {find || filters.length
            ? ' that match'
            : asset.row_count != null && data.has_more
              ? ` of ${asset.row_count.toLocaleString('en-GB')}`
              : ''}
        </Said>
        <IfPage name="query">
          <Link
            to="/query"
            search={() => ({ env: data.env, sql: data.sql })}
            className={cn(
              buttonVariants({ variant: 'outline' }),
              '@min-[40rem]/page:ml-auto',
            )}
          >
            Open as a query
          </Link>
        </IfPage>
      </div>
      {error && !open ? (
        <Said tone="bad">{error} These are the rows from before.</Said>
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
        <p className="m-0 py-4 text-[13px] text-text-3">
          {find || filters.length
            ? 'No row is like that.'
            : 'The table is empty.'}
        </p>
      )}
    </div>
  )
}
