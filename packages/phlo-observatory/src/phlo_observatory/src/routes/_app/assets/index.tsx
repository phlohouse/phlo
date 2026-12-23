/** Every table: search all of them at once, by team, by list and by how they are doing. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { NetworkIcon, PlusIcon, XIcon } from 'lucide-react'
import { z } from 'zod'
import {
  getTablesPage,
  tableSortSchema,
  tableStandingSchema,
  tablesPageSize,
} from '@/lib/data/api/tables'
import { cn } from '@/lib/utils'
import { matchedTitle, tablesSummary, updatedWords } from '@/lib/table-words'
import { useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, number, tableName, teamName } from '@/lib/words'
import { PageTitle, Panel } from '@/components/activity/panel'
import { SearchBox } from '@/components/activity/search-box'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { LayerSwatch } from '@/components/phlo/status'
import { ListActions, ListButton } from '@/components/tables/lists'
import { TeamMenu, TeamSelect } from '@/components/tables/team-menu'
import { Button, buttonVariants } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import type { ListedTable, TablePage } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

const searchSchema = z.object({
  q: z.string().max(200).optional().catch(undefined),
  team: z.string().optional().catch(undefined),
  list: z.string().optional().catch(undefined),
  state: tableStandingSchema.optional().catch(undefined),
  sort: tableSortSchema.optional().catch(undefined),
  page: z.number().int().min(1).optional().catch(undefined),
})
type TablesSearch = z.infer<typeof searchSchema>

export const Route = createFileRoute('/_app/assets/')({
  validateSearch: searchSchema,
  loaderDeps: ({ search }) => search,
  loader: ({ deps: { page = 1, ...filter } }) =>
    getTablesPage({ data: { ...filter, offset: (page - 1) * tablesPageSize } }),
  head: () => ({ meta: [{ title: 'Tables · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: TablesPage,
})

const filters = [
  { state: 'attention', label: 'Needs attention' },
  { state: 'ready', label: 'Ready to use' },
  { state: 'never_loaded', label: 'Never loaded' },
] as const

const sorts = [
  { value: 'used', label: 'Most used' },
  { value: 'name', label: 'A to Z' },
  { value: 'updated', label: 'Updated last' },
] as const

function TablesPage() {
  const { tables, lists } = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const { env, q, team, state } = search
  const list = lists?.find(({ id }) => id === search.list)
  const set = (next: TablesSearch) =>
    void navigate({
      search: (previous) => ({ ...previous, page: undefined, ...next }),
      replace: true,
      resetScroll: false,
    })
  const where = list?.name ?? (team ? teamName(team) : undefined)
  const narrowed = Boolean(q || team || state || search.list)
  return (
    <>
      <PageHeader
        title="Tables"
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
      <div className="grid min-h-0 flex-1 lg:grid-cols-[212px_minmax(0,1fr)]">
        <TeamMenu
          env={env}
          tables={tables}
          lists={lists}
          filters={{ q, state, sort: search.sort }}
          team={team}
          list={search.list}
        />
        <div className="flex min-h-0 min-w-0 flex-col gap-4 overflow-y-auto p-4 lg:px-7 lg:pt-6">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <PageTitle
              title={
                <>
                  {where ? `${where}: ` : ''}
                  {matchedTitle(tables, narrowed, q)}
                </>
              }
            >
              {narrowed
                ? `Of ${counted(tables.total, 'table')} in all.`
                : tablesSummary(tables)}
            </PageTitle>
            {list ? (
              <ListActions
                key={list.id}
                env={env}
                list={list}
                onDeleted={() => set({ list: undefined })}
              />
            ) : null}
          </div>
          <Narrow
            tables={tables}
            lists={lists}
            search={search}
            onChange={set}
          />
          {tables.items.length ? (
            <TablePanel
              env={env}
              tables={tables}
              zone={zone}
              onPage={(page) => set({ page: page > 1 ? page : undefined })}
            />
          ) : (
            <NothingFound
              env={env}
              tables={tables}
              q={q}
              narrowed={Boolean(team || state || search.list)}
              onSearch={(words) => set({ q: words })}
              onClear={() =>
                set({
                  q: undefined,
                  team: undefined,
                  list: undefined,
                  state: undefined,
                })
              }
            />
          )}
        </div>
      </div>
    </>
  )
}

/** The search box and the filters, which can be combined. */
function Narrow({
  tables,
  lists,
  search,
  onChange: set,
}: {
  tables: TablePage
  lists: ReturnType<typeof Route.useLoaderData>['lists']
  search: TablesSearch
  onChange: (next: TablesSearch) => void
}) {
  const { q, team, state } = search
  // The first search waits for the columns to be read, and then finds more.
  useRefresh(q && !tables.columns_searched ? 3 : 60)
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <SearchBox
          key={`${team}:${search.list}`}
          value={q ?? ''}
          onChange={(text) => set({ q: text || undefined })}
          placeholder="Search names, columns and descriptions"
          className="w-full sm:w-[360px]"
        />
        <TeamSelect
          tables={tables}
          lists={lists}
          team={team}
          list={search.list}
          onPick={(pick) => set({ team: undefined, list: undefined, ...pick })}
        />
        <StateFilters
          tables={tables}
          state={state}
          onPick={(next) => set({ state: next })}
        />
        <Select
          aria-label="Sort by"
          className="w-[150px] sm:ml-auto lg:h-8"
          value={search.sort ?? 'used'}
          onValueChange={(sort) =>
            set({ sort: sort === 'used' ? undefined : sort })
          }
          options={sorts}
        />
      </div>
      {q && !tables.columns_searched ? (
        <p role="status" className="m-0 text-[13px] text-text-3">
          phlo is still reading the column names of some tables, so it searched
          names and descriptions for now.
        </p>
      ) : null}
    </>
  )
}

/** Narrows the list to tables in one state. Pressing it again shows them all. */
function StateFilters({
  tables,
  state,
  onPick,
}: {
  tables: TablePage
  state: TablesSearch['state']
  onPick: (state: TablesSearch['state']) => void
}) {
  return (
    <div
      role="group"
      aria-label="How they are doing"
      className="flex flex-wrap gap-2"
    >
      {filters
        .filter(
          (filter) =>
            filter.state !== 'never_loaded' ||
            tables.never_loaded > 0 ||
            state === 'never_loaded',
        )
        .map((filter) => {
          const on = state === filter.state
          return (
            <button
              key={filter.state}
              type="button"
              aria-pressed={on}
              onClick={() => onPick(on ? undefined : filter.state)}
              className={cn(
                'flex h-9 cursor-pointer items-center gap-1.5 rounded-full border px-3 text-[13px] whitespace-nowrap lg:h-8',
                on
                  ? 'border-foreground bg-foreground text-background'
                  : 'border-border bg-card text-text-2 hover:bg-soft',
              )}
            >
              {filter.label}
              {on ? <XIcon className="size-3" aria-hidden /> : null}
            </button>
          )
        })}
    </div>
  )
}

const columns =
  'lg:grid lg:grid-cols-[10px_minmax(0,1.25fr)_minmax(0,1fr)_110px_132px_84px_28px] lg:items-center lg:gap-3'

function TablePanel({
  env,
  tables,
  zone,
  onPage,
}: {
  env: Env
  tables: TablePage
  zone: string
  onPage: (page: number) => void
}) {
  const last = tables.offset + tables.items.length
  const page = tables.offset / tablesPageSize + 1
  return (
    <Panel aria-label="Tables" className="shrink-0 overflow-hidden">
      <div
        aria-hidden
        className={cn(
          'hidden h-[34px] border-b border-line px-[18px] text-xs text-muted-foreground',
          columns,
        )}
      >
        <span />
        <span>Table</span>
        <span>What it is</span>
        <span>Team</span>
        <span>Updated</span>
        <span
          className="text-right"
          title="Times it was queried or opened here"
        >
          Used, 7 days
        </span>
        <span />
      </div>
      <ul className="m-0 list-none p-0">
        {tables.items.map((table) => (
          <Row
            key={table.asset_id}
            env={env}
            table={table}
            zone={zone}
            now={tables.observed_at}
          />
        ))}
      </ul>
      <div className="flex min-h-[50px] items-center gap-2 px-3 pl-[18px]">
        <span role="status" className="text-[12.5px] text-muted-foreground">
          {number(tables.offset + 1)} to {number(last)} of{' '}
          {number(tables.matched)}
        </span>
        <Button
          variant="outline"
          className="ml-auto"
          disabled={tables.offset === 0}
          onClick={() => onPage(page - 1)}
        >
          Back
        </Button>
        <Button
          variant="outline"
          disabled={last >= tables.matched}
          onClick={() => onPage(page + 1)}
        >
          Next
        </Button>
      </div>
    </Panel>
  )
}

const behind = new Set<ListedTable['state']>(['stopped', 'late'])

function Row({
  env,
  table,
  zone,
  now,
}: {
  env: Env
  table: ListedTable
  zone: string
  now: string
}) {
  return (
    <li
      className={cn(
        'relative flex flex-wrap items-center gap-x-3 gap-y-0.5 border-b border-line-soft px-[18px] py-2.5 text-[13px] text-text-2 hover:bg-soft lg:h-[42px] lg:py-0',
        columns,
      )}
    >
      {table.layer ? <LayerSwatch layer={table.layer} size="lg" /> : <span />}
      <Link
        to="/assets/$assetId"
        params={{ assetId: table.asset_id }}
        search={{ env }}
        title={table.asset_id}
        className="min-w-0 flex-1 truncate font-mono text-[12.5px] text-foreground after:absolute after:inset-0 lg:flex-none"
      >
        {tableName(table.asset_id)}
      </Link>
      <span
        className="order-last w-full truncate lg:order-none lg:w-auto"
        title={table.description ?? undefined}
      >
        {table.column ? (
          <>
            Has the column{' '}
            <span className="font-mono text-[12.5px]">{table.column}</span>
          </>
        ) : (
          (table.description ?? '')
        )}
      </span>
      <span className="truncate" title={table.team}>
        {teamName(table.team)}
      </span>
      <span
        className={cn(
          'truncate tabular-nums',
          behind.has(table.state) && 'text-bad-text',
        )}
      >
        {updatedWords(table, zone, now)}
      </span>
      <span className="hidden text-right font-mono text-xs lg:inline">
        {number(table.uses)}
      </span>
      <span className="relative z-1 hidden lg:flex">
        <ListButton env={env} asset={table.asset_id} compact />
      </span>
    </li>
  )
}

function NothingFound({
  env,
  tables,
  q,
  narrowed,
  onSearch,
  onClear,
}: {
  env: Env
  tables: TablePage
  q?: string
  narrowed: boolean
  onSearch: (words: string) => void
  onClear: () => void
}) {
  const near = tables.did_you_mean
  return (
    <>
      <p className="m-0 text-[13px] text-text-2">
        {q
          ? `phlo looked at names${tables.columns_searched ? ', columns' : ''} and descriptions${narrowed ? ' of the tables you chose' : ''}.`
          : tables.total
            ? 'No table is like that.'
            : 'There are no tables yet.'}
      </p>
      {near ? (
        <Panel className="flex flex-col items-start gap-3 p-4 lg:p-5">
          <h3 className="m-0 text-sm font-medium">
            Did you mean <span className="font-mono">{near}</span>?
          </h3>
          <Button onClick={() => onSearch(near)}>Search for {near}</Button>
        </Panel>
      ) : null}
      {tables.total && narrowed ? (
        <Button variant="outline" className="self-start" onClick={onClear}>
          Show all {counted(tables.total, 'table')}
        </Button>
      ) : null}
      <Panel className="flex flex-col items-start gap-3 p-4 lg:p-5">
        <h3 className="m-0 text-sm font-medium">
          {tables.total
            ? 'Or perhaps it isn’t here yet'
            : 'Put something in it'}
        </h3>
        <p className="m-0 text-[13px] text-text-2">
          Load a file, or connect the system the data is in.
        </p>
        <Link
          to="/sources"
          search={{ env }}
          className={buttonVariants({ variant: 'outline' })}
        >
          <PlusIcon /> Add data
        </Link>
      </Panel>
    </>
  )
}
