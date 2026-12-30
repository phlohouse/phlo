/** Every table: search all of them at once, and see how one is doing beside the list. */
import * as React from 'react'
import { Link, createFileRoute, redirect } from '@tanstack/react-router'
import { NetworkIcon, PlusIcon, Undo2Icon } from 'lucide-react'
import { z } from 'zod'
import { WhatItIs } from '@/components/assets/said'
import { assetTabSchema, getAssetDetail, tabOf } from '@/lib/data/api/assets'
import { getDroppedTables } from '@/lib/data/api/dropped-tables'
import {
  getTablesPage,
  layerNameSchema,
  tableSortSchema,
  tableStandingSchema,
  tablesPageSize,
} from '@/lib/data/api/tables'
import { NO_DOMAIN } from '@/lib/domains'
import { exportWords } from '@/lib/exported'
import { dropOf, droppedByName, updatedWords } from '@/lib/table-words'
import { moment, useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import { counted, number, tableName } from '@/lib/words'
import { SearchBox } from '@/components/activity/search-box'
import { LoadMarks } from '@/components/assets/parts'
import {
  TableActions,
  TableBody,
  TableDialogs,
  TableTabs,
} from '@/components/assets/view'
import { DomainHeading, useDomains } from '@/components/phlo/domain'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { KindMark } from '@/components/phlo/status'
import { AskedFor } from '@/components/problems/reports-about'
import { DroppedHere, DroppedTables } from '@/components/tables/dropped'
import { ListActions } from '@/components/tables/lists'
import { Button, buttonVariants } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import { Select } from '@/components/ui/select'
import { ListPad, PickHeader, Split, usePicked } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import { Tabs, TabsContent } from '@/components/ui/tabs'
import { Segmented } from '@/components/ui/toggle-group'
import type { Asked } from '@/components/problems/dialogs'
import type { TableDialog, TableView } from '@/components/assets/view'
import type { Column, Group } from '@/components/ui/table'
import type { Dropped } from '@/lib/table-words'
import type { Env } from '@/lib/data/types'
import type { ListedTable, TableList, TablePage } from '@/lib/data/api/tables'

const searchSchema = z.object({
  q: z.string().max(200).optional().catch(undefined),
  domain: z.string().optional().catch(undefined),
  list: z.string().optional().catch(undefined),
  state: tableStandingSchema.optional().catch(undefined),
  /** The exported files, and not the tables. */
  kind: z.literal('file').optional().catch(undefined),
  layer: layerNameSchema.optional().catch(undefined),
  sort: tableSortSchema.optional().catch(undefined),
  /** The domain whose tables show, when there are too many to show all. */
  open: z.string().optional().catch(undefined),
  page: z.number().int().min(1).optional().catch(undefined),
  /** The table beside the list, and the part of it that is open. */
  pick: z.string().optional().catch(undefined),
  tab: assetTabSchema.optional().catch(undefined),
  /** The dropped tables, over the list. */
  dropped: z.literal(true).optional().catch(undefined),
})
type TablesSearch = z.infer<typeof searchSchema>

export const Route = createFileRoute('/_app/assets/')({
  validateSearch: searchSchema,
  loaderDeps: ({
    search: { pick: _pick, tab: _tab, dropped: _dropped, ...search },
  }) => search,
  loader: async ({ deps: { page = 1, kind, ...filter } }) => {
    const found = await getTablesPage({
      data: {
        ...filter,
        // A search finds exported files among the tables, and a list can have some.
        kind: kind ?? (filter.q || filter.list ? undefined : 'table'),
        offset: (page - 1) * tablesPageSize,
      },
    })
    const last = Math.max(1, Math.ceil(found.tables.matched / tablesPageSize))
    if (page > last)
      throw redirect({
        to: '/assets',
        search: { ...filter, kind, page: last > 1 ? last : undefined },
      })
    return found
  },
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

const narrowings = ['q', 'domain', 'list', 'state', 'layer', 'kind'] as const

/** The tables under their domains: all of them, or one domain's when they don't fit on a page. */
function useTableGroups(files: boolean, onOpen: (domain: string) => void) {
  const { tables, headings, open } = Route.useLoaderData()
  const noun = files ? 'file' : 'table'
  const own = useDomains(tables.items, (table) => table.domain, {
    noun,
    isBehind: (table) => behind.has(table.state),
  })
  if (!headings) return own
  const groups = headings.map(
    ({ domain, matched, tables: all, attention }) => ({
      key: domain,
      rows: domain === open ? tables.items : [],
      title: (
        <DomainHeading
          name={domain}
          count={matched}
          noun={noun}
          // How many of only some of its tables are behind is not known.
          behind={matched === all ? attention : 0}
          open={domain === open}
          onToggle={() => onOpen(domain === open ? '' : domain)}
        />
      ),
    }),
  )
  return { rows: tables.items, groups }
}

function TablesPage() {
  const { tables, lists } = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const { env, q, domain, state, layer, kind, pick } = search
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
  const files = kind === 'file'
  const { rows, groups } = useTableGroups(files, (shown) =>
    set({ open: shown, page: undefined }),
  )
  const picking = usePicked(rows, (table) => table.asset_id, pick, open)
  const narrowed = narrowings.some((key) => search[key])
  const dropped = useDropped(env)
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
            kind={kind}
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
            <Button
              variant="outline"
              title="Tables that somebody dropped, and can bring back"
              onClick={() => set({ dropped: true })}
            >
              <Undo2Icon /> Dropped
            </Button>
            <Link to="/sources" search={{ env }} className={buttonVariants()}>
              <PlusIcon /> Add data
            </Link>
          </>
        }
      />
      {search.dropped ? (
        <DroppedTables env={env} onClose={() => set({ dropped: undefined })} />
      ) : null}
      <Split
        name="tables"
        picked={pick !== undefined}
        list={
          <>
            <div className="flex shrink-0 flex-wrap items-center gap-1.5 border-b border-line px-3 py-1.5">
              <SearchBox
                key={`${domain}:${search.list}`}
                value={q ?? ''}
                onChange={(text) => narrow({ q: text || undefined })}
                placeholder="Search names, columns and descriptions"
                className="w-full min-w-40 @min-[40rem]/page:flex-1"
              />
              {kind ? null : (
                <>
                  <DomainSelect
                    tables={tables}
                    lists={lists}
                    domain={domain}
                    list={search.list}
                    onPick={(next) =>
                      narrow({ domain: undefined, list: undefined, ...next })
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
                </>
              )}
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
            {groups.some(({ title, rows: own }) => title || own.length) ? (
              <TableRows
                tables={tables}
                groups={groups}
                files={files}
                dropped={dropped}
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
                onClear={() =>
                  narrow(
                    Object.fromEntries(
                      narrowings.map((key) => [key, undefined]),
                    ),
                  )
                }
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
  kind,
  onPick,
}: {
  tables: TablePage
  state: TablesSearch['state']
  layer: TablesSearch['layer']
  kind: TablesSearch['kind']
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
    { value: 'off', label: 'Turned off', count: tables.off },
    { value: 'ready', label: 'Ready', count: null },
    { value: 'gold', label: 'Gold', count: gold?.tables ?? 0 },
    { value: 'files', label: 'Exported files', count: tables.files },
  ] as const
  const value = kind ? 'files' : (state ?? (layer === 'gold' ? 'gold' : 'all'))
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
            next === 'all' || next === 'gold' || next === 'files'
              ? undefined
              : tableStandingSchema.parse(next),
          kind: next === 'files' ? 'file' : undefined,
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

function DomainSelect({
  tables,
  lists,
  domain,
  list,
  onPick,
}: {
  tables: TablePage
  lists: Array<TableList> | null
  domain?: string
  list?: string
  onPick: (search: { domain?: string; list?: string }) => void
}) {
  return (
    <Select
      aria-label="Domain or list"
      className="w-[128px]"
      value={list ? `list:${list}` : domain ? `domain:${domain}` : ''}
      onValueChange={(value) =>
        onPick({
          domain: value.startsWith('domain:') ? value.slice(5) : undefined,
          list: value.startsWith('list:') ? value.slice(5) : undefined,
        })
      }
      options={[
        { value: '', label: 'Every domain' },
        ...tables.domains.map((row) => ({
          value: `domain:${row.domain}`,
          label: `${row.domain}, ${number(row.tables)}`,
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

/** The tables that are gone. A lakehouse that cannot tell shows none. */
function useDropped(env: Env): Dropped {
  const { value } = useRead(['dropped-lately', env], () =>
    getDroppedTables({ data: { env, days: 30 } }),
  )
  return React.useMemo(() => droppedByName(value?.items ?? []), [value])
}

const tableColumns = (
  zone: string,
  now: string,
  dropped: Dropped,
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
    className: '@max-two/page:flex-1',
    cell: (table) => (
      <span className="flex min-w-0 items-center gap-2">
        <KindMark kind={table.kind} layer={table.layer} />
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
    width: '108px',
    title: (table) => {
      const drop = dropOf(dropped, table)
      return drop
        ? `Dropped ${moment(drop.dropped_at, zone, now)}`
        : updatedWords(table, zone, now)
    },
    className: (table) =>
      cn(
        'tabular-nums',
        dropOf(dropped, table)
          ? 'text-warn-ink'
          : behind.has(table.state) && 'text-bad-text',
      ),
    cell: (table) =>
      dropOf(dropped, table) ? 'Dropped' : updatedWords(table, zone, now),
  },
  {
    key: 'used',
    head: 'Used, 7 d',
    hint: 'Times it was queried or opened here in the last 7 days',
    width: '76px',
    kind: 'number',
    phone: 'hide',
    cell: (table) => (table.kind === 'file' ? '' : number(table.uses)),
  },
]

/** An exported file is not queried, so there is no column for how often. */
const fileColumns: typeof tableColumns = (...props) =>
  tableColumns(...props).flatMap((column) => {
    if (column.key === 'table') return { ...column, head: 'Exported file' }
    if (column.key === 'loads') return { ...column, head: 'Last 24 times' }
    if (column.key === 'updated')
      return { ...column, head: 'Written', width: '108px' }
    return []
  })

/** "11 domains, 398 tables", or which of them show when they don't fit on a page. */
function shownWords(tables: TablePage, groups: Array<Group<ListedTable>>) {
  const { matched, offset, items } = tables
  const named = groups.filter(({ key }) => key !== NO_DOMAIN).length
  const domains = groups.length > 1 ? counted(named, 'domain') : ''
  if (domains && matched <= tablesPageSize)
    return `${domains}${matched ? `, ${counted(matched, 'table')}` : ''}`
  const range = `${number(offset + 1)} to ${number(offset + items.length)} of ${number(matched)}`
  return domains ? `${domains}, ${range} in ${items[0]?.domain}` : range
}

function TableRows({
  tables,
  groups,
  files,
  dropped,
  picked,
  onPick,
  onPage,
}: {
  tables: TablePage
  /** Under a heading for each domain. */
  groups: Array<Group<ListedTable>>
  /** Every row is an exported file. */
  files: boolean
  dropped: Dropped
  picked: string | undefined
  onPick: (id: string) => void
  onPage: (page: number) => void
}) {
  const zone = useTimeZone()
  const last = tables.offset + tables.items.length
  const page = tables.offset / tablesPageSize + 1
  return (
    <DataTable
      label={files ? 'Exported files' : 'Tables'}
      stacks
      fills
      groups={groups}
      rowKey={(table) => table.asset_id}
      isSelected={(table) => table.asset_id === picked}
      columns={(files ? fileColumns : tableColumns)(
        zone,
        tables.observed_at,
        dropped,
        picked,
        onPick,
      )}
      footer={
        <>
          <Said as="span">{shownWords(tables, groups)}</Said>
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

/** What the page says it is, or the list while that is being read. */
function known(
  env: Env,
  id: string,
  page: TableView | undefined | null,
  row: ListedTable | undefined,
  filed: TablesSearch['kind'],
) {
  const said = page?.asset ?? row
  const { exported } = page?.asset ?? {}
  return {
    kind: exported ? 'file' : page ? 'table' : (row?.kind ?? filed ?? 'table'),
    layer: said?.layer ?? null,
    about: exported
      ? exportWords(exported)
      : said && <WhatItIs env={env} table={id} text={said.description} />,
  } as const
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
  const { env, tab: asked = 'overview', kind: filed } = Route.useSearch()
  const navigate = Route.useNavigate()
  const [dialog, setDialog] = React.useState<TableDialog>()
  const [wish, setWish] = React.useState<Asked>()
  const read = useRead(['table', env, id, asked], () =>
    getAssetDetail({ data: { id, env, tab: asked } }),
  )
  const page = read.value
  const { kind, layer, about } = known(env, id, page, row, filed)
  const tab = tabOf(kind, asked)
  const set = (change: TablesSearch) =>
    void navigate({
      search: (before) => ({ ...before, ...change }),
      replace: true,
      resetScroll: false,
    })
  return (
    <>
      <PickHeader
        mark={<KindMark kind={kind} layer={layer} />}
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
        {about}
      </PickHeader>
      {page?.dropped ? (
        <DroppedHere env={env} dropped={page.dropped} />
      ) : (
        <Tabs
          className="flex-1"
          value={tab}
          onValueChange={(value) => {
            const chosen = assetTabSchema.parse(value)
            set({ tab: chosen === 'overview' ? undefined : chosen })
          }}
        >
          <TableTabs tab={tab} kind={kind} />
          <AskedFor asked={wish} table={id} />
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
      )}
      {page ? (
        <TableDialogs
          page={page}
          dialog={dialog}
          onAsked={setWish}
          onClose={() => setDialog(undefined)}
        />
      ) : null}
    </>
  )
}

function NothingYet({ total }: { total: number }) {
  return (
    <div className="p-3 @two/page:p-4">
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
            ? 'Nothing here is like that.'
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
