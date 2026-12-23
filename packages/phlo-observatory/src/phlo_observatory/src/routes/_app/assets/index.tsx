/** Every table: search all of them at once, and see how one is doing beside the list. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { NetworkIcon, PlusIcon } from 'lucide-react'
import { z } from 'zod'
import { assetTabSchema, getAssetDetail } from '@/lib/data/api/assets'
import {
  getTablesPage,
  layerNameSchema,
  tableSortSchema,
  tableStandingSchema,
  tablesPageSize,
} from '@/lib/data/api/tables'
import { updatedWords } from '@/lib/table-words'
import { useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import { counted, number, tableName, teamName } from '@/lib/words'
import { SearchBox } from '@/components/activity/search-box'
import { LoadMarks } from '@/components/assets/parts'
import {
  TableActions,
  TableBody,
  TableDialogs,
  TableTabs,
} from '@/components/assets/view'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { LayerSwatch } from '@/components/phlo/status'
import { ListActions } from '@/components/tables/lists'
import { Button, buttonVariants } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import { Select } from '@/components/ui/select'
import { ListPad, PickHeader, Split, usePicked } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import { Tabs, TabsContent } from '@/components/ui/tabs'
import { Segmented } from '@/components/ui/toggle-group'
import type { TableDialog } from '@/components/assets/view'
import type { Column } from '@/components/ui/table'
import type { ListedTable, TableList, TablePage } from '@/lib/data/api/tables'

const searchSchema = z.object({
  q: z.string().max(200).optional().catch(undefined),
  team: z.string().optional().catch(undefined),
  list: z.string().optional().catch(undefined),
  state: tableStandingSchema.optional().catch(undefined),
  layer: layerNameSchema.optional().catch(undefined),
  sort: tableSortSchema.optional().catch(undefined),
  page: z.number().int().min(1).optional().catch(undefined),
  /** The table beside the list, and the part of it that is open. */
  pick: z.string().optional().catch(undefined),
  tab: assetTabSchema.optional().catch(undefined),
})
type TablesSearch = z.infer<typeof searchSchema>

export const Route = createFileRoute('/_app/assets/')({
  validateSearch: searchSchema,
  loaderDeps: ({ search: { pick: _pick, tab: _tab, ...search } }) => search,
  loader: ({ deps: { page = 1, ...filter } }) =>
    getTablesPage({ data: { ...filter, offset: (page - 1) * tablesPageSize } }),
  staleTime: 10_000,
  head: () => ({ meta: [{ title: 'Tables · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: TablesPage,
})

const sorts = [
  { value: 'used', label: 'Most used' },
  { value: 'name', label: 'A to Z' },
  { value: 'updated', label: 'Updated last' },
] as const

const unfiltered = {
  q: undefined,
  team: undefined,
  list: undefined,
  state: undefined,
  layer: undefined,
}

function TablesPage() {
  const { tables, lists } = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const { env, q, team, state, layer, pick } = search
  const list = lists?.find(({ id }) => id === search.list)
  const set = (next: TablesSearch, replace = true) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace,
      resetScroll: false,
    })
  // Another list starts at its top.
  const narrow = (next: TablesSearch) =>
    set({ page: undefined, pick: undefined, ...next })
  // The first pick is a step of its own, so that Back on a phone shows the list again.
  const open = (id: string) => set({ pick: id }, pick !== undefined)
  const picking = usePicked(tables.items, (table) => table.asset_id, pick, open)
  const narrowed = Boolean(q || team || state || layer || search.list)
  // The first search waits for the columns to be read, and then finds more.
  useRefresh(q && !tables.columns_searched ? 3 : 60)
  return (
    <>
      <PageHeader
        title="Tables"
        views={
          <Standing
            tables={tables}
            state={state}
            layer={layer}
            onPick={narrow}
          />
        }
        actions={
          <>
            <Link
              to="/map"
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              <NetworkIcon /> Map
            </Link>
            <Link to="/sources" search={{ env }} className={buttonVariants()}>
              <PlusIcon /> Add data
            </Link>
          </>
        }
      />
      <Split
        picked={pick !== undefined}
        list={
          <>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
              <SearchBox
                key={`${team}:${search.list}`}
                value={q ?? ''}
                onChange={(text) => narrow({ q: text || undefined })}
                placeholder="Search names, columns and descriptions"
                className="w-full min-w-40 sm:flex-1"
              />
              <TeamSelect
                tables={tables}
                lists={lists}
                team={team}
                list={search.list}
                onPick={(next) =>
                  narrow({ team: undefined, list: undefined, ...next })
                }
              />
              <Select
                aria-label="Sort by"
                className="w-[112px]"
                value={search.sort ?? 'used'}
                onValueChange={(sort) =>
                  narrow({ sort: sort === 'used' ? undefined : sort })
                }
                options={sorts}
              />
              {list ? (
                <ListActions
                  key={list.id}
                  env={env}
                  list={list}
                  onDeleted={() => narrow({ list: undefined })}
                />
              ) : null}
            </div>
            {q && !tables.columns_searched ? (
              <Said tone="info" className="border-b border-line px-3 py-1.5">
                phlo is still reading the column names of some tables, so it
                searched names and descriptions for now.
              </Said>
            ) : null}
            {tables.items.length ? (
              <TableRows
                tables={tables}
                picked={picking.id}
                onPick={open}
                onPage={(page) =>
                  set({ page: page > 1 ? page : undefined, pick: undefined })
                }
              />
            ) : (
              <NothingFound
                tables={tables}
                q={q}
                narrowed={narrowed}
                onSearch={(words) => narrow({ q: words })}
                onClear={() => narrow(unfiltered)}
              />
            )}
          </>
        }
        detail={
          picking.id === undefined ? (
            <NothingYet total={tables.total} />
          ) : (
            <TablePane
              key={picking.id}
              id={picking.id}
              row={picking.row}
              previous={picking.previous}
              next={picking.next}
              onPick={open}
            />
          )
        }
      />
    </>
  )
}

/** All tables, those that are behind, or the finished ones. */
function Standing({
  tables,
  state,
  layer,
  onPick,
}: {
  tables: TablePage
  state: TablesSearch['state']
  layer: TablesSearch['layer']
  onPick: (next: TablesSearch) => void
}) {
  const gold = tables.layers.find((row) => row.layer === 'gold')
  const options = [
    { value: 'all', label: 'All', count: tables.total },
    { value: 'attention', label: 'Behind', count: tables.attention },
    {
      value: 'never_loaded',
      label: 'Never loaded',
      count: tables.never_loaded,
    },
    { value: 'ready', label: 'Ready', count: null },
    { value: 'gold', label: 'Gold', count: gold?.tables ?? 0 },
  ] as const
  const value = state ?? (layer === 'gold' ? 'gold' : 'all')
  const shown = options.filter(
    (option) =>
      option.value === value ||
      option.value === 'all' ||
      option.value === 'attention' ||
      (option.value !== 'ready' && option.count),
  )
  return (
    <Segmented
      aria-label="Which tables to show"
      value={value}
      onValueChange={(next) =>
        onPick({
          state:
            next === 'all' || next === 'gold'
              ? undefined
              : tableStandingSchema.parse(next),
          layer: next === 'gold' ? 'gold' : undefined,
        })
      }
      options={shown.map(({ value: each, label, count }) => ({
        value: each,
        label: count === null ? label : `${label} ${number(count)}`,
      }))}
    />
  )
}

function TeamSelect({
  tables,
  lists,
  team,
  list,
  onPick,
}: {
  tables: TablePage
  lists: Array<TableList> | null
  team?: string
  list?: string
  onPick: (search: { team?: string; list?: string }) => void
}) {
  return (
    <Select
      aria-label="Team or list"
      className="w-[128px]"
      value={list ? `list:${list}` : team ? `team:${team}` : ''}
      onValueChange={(value) =>
        onPick({
          team: value.startsWith('team:') ? value.slice(5) : undefined,
          list: value.startsWith('list:') ? value.slice(5) : undefined,
        })
      }
      options={[
        { value: '', label: 'Every team' },
        ...tables.teams.map((row) => ({
          value: `team:${row.team}`,
          label: `${teamName(row.team)}, ${number(row.tables)}`,
        })),
        ...(lists ?? []).map((item) => ({
          value: `list:${item.id}`,
          label: `${item.name}, ${number(item.tables.length)}`,
        })),
      ]}
    />
  )
}

const behind = new Set<ListedTable['state']>(['stopped', 'late'])

const tableColumns = (
  zone: string,
  now: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<ListedTable>> => [
  {
    key: 'table',
    head: 'Table',
    title: (table) =>
      [
        table.asset_id,
        table.column ? `has the column ${table.column}` : table.description,
      ]
        .filter(Boolean)
        .join(': '),
    className: 'max-lg:flex-1',
    cell: (table) => (
      <span className="flex min-w-0 items-center gap-2">
        {table.layer ? <LayerSwatch layer={table.layer} /> : null}
        <RowButton
          onClick={() => onPick(table.asset_id)}
          aria-current={table.asset_id === picked ? 'true' : undefined}
          className="font-mono text-[12.5px]"
        >
          {tableName(table.asset_id)}
          {table.column ? (
            <span className="text-muted-foreground"> .{table.column}</span>
          ) : null}
        </RowButton>
      </span>
    ),
  },
  {
    key: 'loads',
    head: 'Last 24 loads',
    width: '136px',
    phone: 'hide',
    cell: (table) => <LoadMarks table={table} zone={zone} now={now} />,
  },
  {
    key: 'updated',
    head: 'Updated',
    width: '96px',
    title: (table) => updatedWords(table, zone, now),
    className: (table) =>
      cn('tabular-nums', behind.has(table.state) && 'text-bad-text'),
    cell: (table) => updatedWords(table, zone, now),
  },
  {
    key: 'used',
    head: 'Used, 7 d',
    hint: 'Times it was queried or opened here in the last 7 days',
    width: '76px',
    kind: 'number',
    phone: 'hide',
    cell: (table) => number(table.uses),
  },
]

function TableRows({
  tables,
  picked,
  onPick,
  onPage,
}: {
  tables: TablePage
  picked: string | undefined
  onPick: (id: string) => void
  onPage: (page: number) => void
}) {
  const zone = useTimeZone()
  const last = tables.offset + tables.items.length
  const page = tables.offset / tablesPageSize + 1
  return (
    <DataTable
      label="Tables"
      stacks
      fills
      rows={tables.items}
      rowKey={(table) => table.asset_id}
      isSelected={(table) => table.asset_id === picked}
      columns={tableColumns(zone, tables.observed_at, picked, onPick)}
      footer={
        <>
          <Said as="span">
            {number(tables.offset + 1)} to {number(last)} of{' '}
            {number(tables.matched)}
          </Said>
          {tables.matched > tablesPageSize ? (
            <span className="ml-auto flex gap-1.5">
              <Button
                variant="outline"
                size="sm"
                disabled={tables.offset === 0}
                onClick={() => onPage(page - 1)}
              >
                Back
              </Button>
              <Button
                variant="outline"
                size="sm"
                disabled={last >= tables.matched}
                onClick={() => onPage(page + 1)}
              >
                Next
              </Button>
            </span>
          ) : null}
        </>
      }
    />
  )
}

/** One table beside the list. What the list knows about it shows at once. */
function TablePane({
  id,
  row,
  previous,
  next,
  onPick,
}: {
  id: string
  row: ListedTable | undefined
  previous?: () => void
  next?: () => void
  onPick: (id: string) => void
}) {
  const { env, tab = 'overview' } = Route.useSearch()
  const navigate = Route.useNavigate()
  const [dialog, setDialog] = React.useState<TableDialog>()
  const read = useRead(['table', env, id, tab], () =>
    getAssetDetail({ data: { id, env, tab } }),
  )
  const page = read.value
  const layer = page?.asset.layer ?? row?.layer
  const about = page?.asset.description ?? row?.description
  const set = (change: TablesSearch) =>
    void navigate({
      search: (before) => ({ ...before, ...change }),
      replace: true,
      resetScroll: false,
    })
  return (
    <>
      <PickHeader
        mark={layer ? <LayerSwatch layer={layer} /> : null}
        title={<span title={id}>{tableName(id)}</span>}
        code
        previous={previous}
        next={next}
        onBack={() => set({ pick: undefined })}
        actions={
          page ? (
            <TableActions page={page} compact onDialog={setDialog} />
          ) : null
        }
      >
        {about ??
          (page || row ? 'Nobody has said what this is yet.' : undefined)}
      </PickHeader>
      <Tabs
        className="flex-1"
        value={tab}
        onValueChange={(value) => {
          const chosen = assetTabSchema.parse(value)
          set({ tab: chosen === 'overview' ? undefined : chosen })
        }}
      >
        <TableTabs tab={tab} />
        <TabsContent value={tab} className="flex flex-col">
          {page ? (
            <TableBody
              page={page}
              onOpen={onPick}
              onTab={(chosen) => set({ tab: chosen })}
              onDialog={setDialog}
            />
          ) : (
            <ListPad>
              <Ready read={read} lines={8}>
                {() => null}
              </Ready>
            </ListPad>
          )}
        </TabsContent>
      </Tabs>
      {page ? (
        <TableDialogs
          page={page}
          dialog={dialog}
          onClose={() => setDialog(undefined)}
        />
      ) : null}
    </>
  )
}

function NothingYet({ total }: { total: number }) {
  return (
    <div className="p-3 lg:p-4">
      <EmptyState
        title={total ? 'Nothing is picked' : 'There are no tables yet'}
      >
        {total
          ? 'A table that you pick in the list shows here.'
          : 'Load a file, or connect the system the data is in.'}
      </EmptyState>
    </div>
  )
}

function NothingFound({
  tables,
  q,
  narrowed,
  onSearch,
  onClear,
}: {
  tables: TablePage
  q?: string
  narrowed: boolean
  onSearch: (words: string) => void
  onClear: () => void
}) {
  const near = tables.did_you_mean
  return (
    <ListPad className="flex flex-col items-start gap-2 text-[13px]">
      <p className="m-0 text-text-2">
        {q
          ? `Nothing matches “${q}”. phlo looked at names${tables.columns_searched ? ', columns' : ''} and descriptions.`
          : tables.total
            ? 'No table is like that.'
            : 'There are no tables yet.'}
      </p>
      {near ? (
        <Button onClick={() => onSearch(near)}>
          Did you mean <span className="font-mono">{near}</span>?
        </Button>
      ) : null}
      {tables.total && narrowed ? (
        <Button variant="outline" onClick={onClear}>
          Show all {counted(tables.total, 'table')}
        </Button>
      ) : null}
    </ListPad>
  )
}
