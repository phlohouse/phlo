/** Columns that look like personal data and that everyone can read. An admin decides about each. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import {
  CannotDecide,
  PersonalColumns,
  PersonalDialog,
} from '@/components/access/personal-data'
import { AdminsOnly } from '@/components/host/admins-only'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import {
  BackToList,
  Block,
  Line,
  Lines,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { canChange } from '@/lib/access'
import { getAdminIdentity } from '@/lib/data/api/admin'
import {
  getPersonalData,
  lookForPersonalData,
} from '@/lib/data/api/personal-data'
import { ago } from '@/lib/time'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { counted, errorWords, listed } from '@/lib/words'
import type { PersonalAsk } from '@/components/access/personal-data'
import type { AdminAccess } from '@/lib/data/api/admin'
import type { PersonalColumn, PersonalData } from '@/lib/data/api/personal-data'

export const Route = createFileRoute('/_app/personal-data')({
  validateSearch: z.object({
    /** The table beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [found, access] = await Promise.all([
      getPersonalData({ data: { env } }),
      getAdminIdentity(),
    ])
    return { found, access, now: new Date().toISOString() }
  },
  head: () => ({ meta: [{ title: 'Personal data · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: PersonalDataPage,
})

type Table = {
  table: string
  columns: Array<PersonalColumn>
  cleared: Array<string>
}

function byTable(found: PersonalData): Array<Table> {
  const tables = new Map<string, Table>()
  const of = (table: string) => {
    const known = tables.get(table) ?? { table, columns: [], cleared: [] }
    tables.set(table, known)
    return known
  }
  for (const column of found.columns) of(column.table).columns.push(column)
  for (const { table, column } of found.not_personal)
    of(table).cleared.push(column)
  return [...tables.values()]
}

function PersonalDataPage() {
  const { found, access, now } = Route.useLoaderData()
  return found && access ? (
    <Found found={found} catalog={access.roleCatalog} now={now} />
  ) : (
    <AdminsOnly
      page="Personal data"
      title="Only admins see where personal data is"
    >
      Ask an admin if a column should be hidden.
    </AdminsOnly>
  )
}

type Shown = {
  found: PersonalData
  catalog: AdminAccess['roleCatalog']
  now: string
}

function Found(shown: Shown) {
  const { found, catalog } = shown
  const { env } = Route.useSearch()
  const router = useRouter()
  const [ask, setAsk] = React.useState<PersonalAsk | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const { look } = found
  const running = look.state === 'running'
  useRefresh(2, running && ask === null)
  const start = async () => {
    setError(null)
    try {
      await lookForPersonalData({ data: { env } })
      await router.invalidate()
    } catch (cause) {
      setError(errorWords(cause))
    }
  }
  return (
    <>
      <PageHeader
        title="Personal data"
        meta={`${counted(found.columns.length, 'column')} to decide about`}
        actions={
          <Button
            variant={look.state === 'never' ? 'default' : 'outline'}
            disabled={running || !found.tables}
            onClick={() => void start()}
          >
            {running
              ? `Looking, ${look.done} of ${look.total}`
              : look.state === 'never'
                ? 'Look at every table'
                : 'Look again'}
          </Button>
        }
      />
      {error ? (
        <Notice tone="bad" strip>
          {error}
        </Notice>
      ) : null}
      <CannotDecide found={found} catalog={catalog} />
      <Tables {...shown} onAsk={setAsk} />
      {ask ? (
        <PersonalDialog
          ask={ask}
          catalog={catalog}
          onClose={() => setAsk(null)}
          onDone={() => void router.invalidate()}
        />
      ) : null}
    </>
  )
}

/** How much phlo has looked at, so that a short list is not taken for a clean one. */
function HowFar({ found, now }: { found: PersonalData; now: string }) {
  const { look, tables, tables_read: read, unread } = found
  return (
    <ListPad className="flex flex-col gap-1.5 border-b border-line text-[13px] text-text-2">
      <p className="m-0" role="status">
        {!tables
          ? 'There are no tables yet.'
          : read === 0
            ? `phlo went by the names of the columns in ${counted(tables, 'table')}. Have it look at values too, to find what a name does not give away.`
            : `phlo looked at up to 1,000 rows in ${read === tables ? (tables === 1 ? 'the one table' : `all ${tables} tables`) : `${read} of ${counted(tables, 'table')}`}${look.finished_at ? `, ${ago(look.finished_at, now)}` : ''}. It keeps none of the values.`}
      </p>
      {look.state === 'failed' ? (
        <Said tone="bad">The last look stopped. {look.message}</Said>
      ) : null}
      {unread.length ? (
        <Fold title={`${counted(unread.length, 'table')} could not be read`}>
          <Lines label="Tables that could not be read">
            {unread.map((table) => (
              <Line key={table}>{table}</Line>
            ))}
          </Lines>
        </Fold>
      ) : null}
    </ListPad>
  )
}

function Tables({
  found,
  catalog,
  now,
  onAsk,
}: Shown & { onAsk: (ask: PersonalAsk) => void }) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const all = byTable(found)
  const undecided = all.filter(({ columns }) => columns.length)
  const decided = all.filter(({ columns }) => !columns.length)
  const picking = usePicked(
    [...undecided, ...decided],
    ({ table }) => table,
    pick,
    open,
  )
  const line = (row: Table) => (
    <PickLine
      key={row.table}
      mark={<StateMark tone={row.columns.length ? 'warn' : 'ok'} />}
      title={row.table}
      when={row.columns.length || undefined}
      picked={row.table === picking.id}
      onPick={() => open(row.table)}
    >
      {row.columns.length
        ? listed([...new Set(row.columns.map(({ called }) => called))])
        : `${listed(row.cleared)} ${row.cleared.length === 1 ? 'is' : 'are'} not personal data`}
    </PickLine>
  )
  return (
    <Split
      side="slim"
      picked={pick !== undefined}
      list={
        <>
          <HowFar found={found} now={now} />
          <ListStrip title="To decide">{undecided.length}</ListStrip>
          {undecided.length ? (
            <PickLines label="Tables to decide about">
              {undecided.map(line)}
            </PickLines>
          ) : (
            <ListPad className="text-[13px] text-text-2">
              {found.tables_read < found.tables
                ? 'No column has a name that says personal data.'
                : 'Nothing that looks like personal data is open to everyone.'}
            </ListPad>
          )}
          {decided.length ? (
            <>
              <ListStrip title="Decided">{decided.length}</ListStrip>
              <PickLines label="Tables you decided about">
                {decided.map(line)}
              </PickLines>
            </>
          ) : null}
        </>
      }
      detail={
        picking.row ? (
          <TablePane
            key={picking.row.table}
            row={picking.row}
            can={canChange(catalog.changes)}
            canHide={found.can_hide}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
            onAsk={onAsk}
          />
        ) : pick ? (
          <ListPad>
            <BackToList onBack={back} />
            <EmptyState title="Nothing left to decide">
              No column of {pick} that looks like personal data is open to
              everyone.
            </EmptyState>
          </ListPad>
        ) : undefined
      }
    />
  )
}

function TablePane({
  row,
  can,
  canHide,
  onAsk,
  ...steps
}: {
  row: Table
  can: boolean
  canHide: boolean
  onAsk: (ask: PersonalAsk) => void
  previous?: () => void
  next?: () => void
  onBack: () => void
}) {
  const { table, columns, cleared } = row
  return (
    <>
      <PickHeader
        mark={<StateMark tone={columns.length ? 'warn' : 'ok'} />}
        title={table}
        code
        {...steps}
      >
        {columns.length
          ? 'Everyone who may read this table sees these columns as they are.'
          : 'There is nothing left to decide about this table.'}
      </PickHeader>
      {columns.length ? (
        <Block title="Looks like personal data" flush>
          <PersonalColumns
            table={table}
            columns={columns}
            can={can}
            canHide={canHide}
            frameless
            onAsk={onAsk}
          />
        </Block>
      ) : null}
      {cleared.length ? (
        <Block title="Not personal data, someone said">
          <Lines label={`Columns of ${table} that are not personal data`}>
            {cleared.map((column) => (
              <Line
                key={column}
                aside={
                  <Button
                    variant="link"
                    disabled={!can}
                    aria-label={`Suggest ${column} again`}
                    onClick={() =>
                      onAsk({ what: 'suggest', table, columns: [column] })
                    }
                  >
                    Suggest it again
                  </Button>
                }
              >
                <span className="font-mono text-[12.5px]">{column}</span>
              </Line>
            ))}
          </Lines>
        </Block>
      ) : null}
    </>
  )
}
