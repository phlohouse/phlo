/** What takes up space: every table, and the rest of the lakehouse's disk. */
import * as React from 'react'
import { createFileRoute, useNavigate, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { CatalogueServiceDialog } from '@/components/host/catalogue-service'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { FilesMoveDialog } from '@/components/host/files-move'
import { ListTop } from '@/components/host/list-top'
import { NotSeen } from '@/components/host/not-seen'
import { PlacePane, TablePane } from '@/components/host/storage-pane'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import { SearchInput } from '@/components/ui/input'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import {
  BackToList,
  ListPad,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import { getHostJobs } from '@/lib/data/api/host'
import { getStorage } from '@/lib/data/api/storage'
import {
  aboutPlace,
  aboutTable,
  isUntidy,
  lakeOf,
  tidyDays,
  tidying,
  whole,
} from '@/lib/storage'
import { size } from '@/lib/table-facts'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { counted, number } from '@/lib/words'
import type { Lake } from '@/lib/storage'
import type {
  CatalogueService,
  Place,
  Storage,
  TableSize,
} from '@/lib/data/api/storage'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/storage')({
  validateSearch: z.object({
    /** The list that shows. The tables when it is left out. */
    show: z.enum(['computer']).optional().catch(undefined),
    /** The one beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [look, host] = await Promise.all([
      getStorage({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { look, host }
  },
  head: () => ({ meta: [{ title: 'Storage · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: StoragePage,
})

function StoragePage() {
  const { look, host } = Route.useLoaderData()
  const { env, show } = Route.useSearch()
  const router = useRouter()
  const [asked, setAsked] = React.useState<Asked | null>(null)
  const found = look?.result ?? null
  const helperRuns = look?.helper.running ?? false
  useRefresh(look?.looking ? 2 : 60, look !== null && asked === null)
  const common = {
    above: look && <ListTop look={look} host={host} />,
    helperRuns,
  }
  return (
    <>
      <Header
        found={found}
        helperRuns={helperRuns}
        onTidy={setAsked}
        onAsk={setAsked}
      />
      {found && show ? (
        <PlaceList found={found} {...common} />
      ) : found ? (
        <TableList
          found={found}
          onTidy={(table) => setAsked([table])}
          {...common}
        />
      ) : (
        <PageBody>
          {look ? (
            <NotSeen what="what takes up space" look={look} />
          ) : (
            <EmptyState title="Only admins see what takes up space">
              How large a table is, is also on its own page.
            </EmptyState>
          )}
        </PageBody>
      )}
      {asked && found ? (
        <AskedDialog
          env={env}
          asked={asked}
          found={found}
          helperRuns={helperRuns}
          onClose={() => {
            setAsked(null)
            void router.invalidate()
          }}
        />
      ) : null}
    </>
  )
}

/** The tables to tidy, or the files or the catalogue of all of them, which can move. */
type Asked = Array<TableSize> | 'files' | CatalogueService

function AskedDialog({
  asked,
  found,
  ...common
}: {
  env: Env
  asked: Asked
  found: Storage
  helperRuns: boolean
  onClose: () => void
}) {
  const lake = lakeOf(found)
  if (asked === 'files')
    return found.home ? <FilesMoveDialog home={found.home} {...common} /> : null
  if ('title' in asked)
    return found.home && found.catalogue ? (
      <CatalogueServiceDialog
        service={asked}
        there={found.catalogue.database}
        inBucket={!found.home.in_project}
        {...common}
      />
    ) : null
  return lake ? <TidyDialog tables={asked} lake={lake} {...common} /> : null
}

/** The service that keeps the catalogue now, if one does. */
const keeperOf = ({ catalogue }: Storage) =>
  catalogue?.services.find(({ name }) => name === catalogue.service)

function facts(found: Storage) {
  const { disk, home, catalogue } = found
  const keeper = keeperOf(found)
  const files = home?.in_project ? home.place : home?.url
  return [
    `${size(disk.free_bytes)} free of ${size(disk.total_bytes)}`,
    ...(files ? [`Table files in ${files}`] : []),
    ...(keeper && catalogue?.database
      ? [`Catalogue in ${keeper.title}, as ${catalogue.database}`]
      : []),
  ].join(' · ')
}

function Header({
  found,
  helperRuns,
  onTidy,
  onAsk,
}: {
  found: Storage | null
  helperRuns: boolean
  onTidy: (tables: Array<TableSize>) => void
  onAsk: (what: 'files' | CatalogueService) => void
}) {
  const home = found?.home
  const keeper = found ? keeperOf(found) : undefined
  // Files that a service reads stay in their bucket.
  const services = keeper ? [keeper] : (found?.catalogue?.services ?? [])
  const untidy = (lakeOf(found)?.tables ?? []).filter(isUntidy)
  return (
    <PageHeader
      title="Storage"
      meta={found ? facts(found) : undefined}
      actions={
        <>
          {home && !keeper ? (
            <Button variant="outline" onClick={() => onAsk('files')}>
              Move the files
            </Button>
          ) : null}
          {services.map((service) => (
            <Button
              key={service.name}
              variant="outline"
              onClick={() => onAsk(service)}
            >
              {keeper ? service.title : `Use ${service.title}`}
            </Button>
          ))}
          {untidy.length ? (
            <Button disabled={!helperRuns} onClick={() => onTidy(untidy)}>
              Tidy {counted(untidy.length, 'table')}
            </Button>
          ) : null}
        </>
      }
    />
  )
}

function TidyDialog({
  env,
  tables,
  lake,
  helperRuns,
  onClose,
}: {
  env: Env
  tables: Array<TableSize>
  lake: Lake
  helperRuns: boolean
  onClose: () => void
}) {
  const [days, setDays] = React.useState(lake.keep_days)
  return (
    <HostChangeDialog
      env={env}
      change={tidying(tables, days, lake.one_history)}
      helperRuns={helperRuns}
      onClose={onClose}
      onDone={() => undefined}
    >
      <Field>
        <FieldLabel>Keep old versions for</FieldLabel>
        <Select
          aria-label="Keep old versions for"
          value={String(days)}
          onValueChange={(value) => setDays(Number(value))}
          options={tidyDays.map((value) => ({
            value: String(value),
            label: value === 365 ? 'A year' : counted(value, 'day'),
          }))}
        />
      </Field>
    </HostChangeDialog>
  )
}

type Shown = { found: Storage; above: React.ReactNode; helperRuns: boolean }

/** What stands above both lists. */
function Top({ found, above }: Omit<Shown, 'helperRuns'>) {
  const { show } = Route.useSearch()
  const navigate = useNavigate()
  const tables = lakeOf(found)?.tables.length
  return (
    <>
      {above}
      {['warn', 'bad'].includes(found.disk.mark) ? (
        <Notice tone={found.disk.mark === 'bad' ? 'bad' : 'warn'} strip>
          The disk is nearly full. Loads fail when nothing is left.
        </Notice>
      ) : null}
      <ListPad className="border-b border-line">
        <Segmented
          aria-label="What to look at"
          fills
          value={show ?? 'tables'}
          options={[
            {
              value: 'tables',
              label: tables ? `Tables ${number(tables)}` : 'Tables',
            },
            { value: 'computer', label: 'On this computer' },
          ]}
          onValueChange={(next) =>
            void navigate({
              to: '.',
              search: ({ env }) => ({
                env,
                show: next === 'computer' ? next : undefined,
              }),
            })
          }
        />
      </ListPad>
    </>
  )
}

const Problems = ({ problems }: { problems: Array<string> }) =>
  problems.map((problem) => (
    <Notice key={problem} tone="warn" strip>
      {problem}
    </Notice>
  ))

// More lines than anyone reads. The largest come first, and the search finds the rest.
const LINES = 200

function TableList({
  found,
  above,
  helperRuns,
  onTidy,
}: Shown & { onTidy: (table: TableSize) => void }) {
  const { env, pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const [typed, setTyped] = React.useState('')
  const lake = lakeOf(found)
  const words = typed.trim().toLowerCase()
  const rows = (lake?.tables ?? []).filter(({ table }) =>
    table.toLowerCase().includes(words),
  )
  const picking = usePicked(rows, ({ table }) => table, pick, open)
  return (
    <Split
      name="storage"
      picked={pick !== undefined}
      list={
        <>
          <Top found={found} above={above} />
          {lake ? (
            <>
              <Problems problems={lake.problems} />
              <ListPad className="border-b border-line">
                <SearchInput
                  aria-label="Find a table"
                  placeholder="Find a table"
                  value={typed}
                  onChange={(event) => setTyped(event.target.value)}
                />
              </ListPad>
              <PickLines label="Tables">
                {rows.slice(0, LINES).map((table) => (
                  <PickLine
                    key={table.table}
                    mark={<StateMark tone={isUntidy(table) ? 'warn' : 'ok'} />}
                    title={table.table}
                    when={whole(table) ? size(whole(table)) : 'No files'}
                    picked={table.table === picking.id}
                    onPick={() => open(table.table)}
                  >
                    {aboutTable(table)}
                  </PickLine>
                ))}
              </PickLines>
              <ListPad className="text-[12.5px] text-muted-foreground">
                {afterTables(lake, rows.length)}
              </ListPad>
            </>
          ) : (
            <ListPad>{found.lake.problem}</ListPad>
          )}
        </>
      }
      detail={
        lake && picking.row ? (
          <TablePane
            key={picking.row.table}
            env={env}
            table={picking.row}
            lake={lake}
            helperRuns={helperRuns}
            onTidy={() => picking.row && onTidy(picking.row)}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
          />
        ) : pick ? (
          <Missing what={`a table called ${pick}`} onBack={back} />
        ) : undefined
      }
    />
  )
}

function afterTables(lake: Lake, shown: number) {
  if (!lake.tables.length) return 'There are no tables yet.'
  if (!shown) return 'No table has a name like that.'
  if (shown > LINES)
    return `And ${number(shown - LINES)} smaller ones. Search to see one of them.`
  return lake.loose_bytes
    ? `${size(lake.loose_bytes)} more is in files of no table: removed tables, branches, and loads that were cut off.`
    : null
}

const Missing = ({ what, onBack }: { what: string; onBack: () => void }) => (
  <ListPad>
    <BackToList onBack={onBack} />
    <EmptyState title="Nothing to show">There is not {what} here.</EmptyState>
  </ListPad>
)

function PlaceList({ found, above }: Shown) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const picking = usePicked<Place>(found.places, ({ id }) => id, pick, open)
  return (
    <Split
      name="storage"
      picked={pick !== undefined}
      list={
        <>
          <Top found={found} above={above} />
          <Problems problems={found.problems} />
          <PickLines label="On this computer">
            {found.places.map((place) => (
              <PickLine
                key={place.id}
                mark={<StateMark tone="none" />}
                title={place.title}
                when={size(place.bytes)}
                picked={place.id === picking.id}
                onPick={() => open(place.id)}
              >
                {aboutPlace(place)}
              </PickLine>
            ))}
          </PickLines>
        </>
      }
      detail={
        picking.row ? (
          <PlacePane
            key={picking.row.id}
            place={picking.row}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
          />
        ) : pick ? (
          <Missing what={`anything called ${pick}`} onBack={back} />
        ) : undefined
      }
    />
  )
}
