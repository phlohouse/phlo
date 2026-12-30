/** The page for asking the lakehouse questions in SQL, and for keeping the answers. */
import * as React from 'react'
import { createFileRoute, getRouteApi } from '@tanstack/react-router'
import { z } from 'zod'
import { AskLine, useSqlWriter } from '@/components/ask/ask-line'
import { useOpenSql } from '@/components/ask/assistant'
import { getQueryWorkspace } from '@/lib/data/api/query'
import { queryWorkspaceKey } from '@/lib/query-workspace'
import { useActionPermission } from '@/components/phlo/action-availability'
import { PageSkeleton, RouteError } from '@/components/phlo/states'
import { useMakeReport } from '@/components/reports/use-make-report'
import { AddToNotebook } from '@/components/notebooks/add-to-notebook'
import { MakeTable } from '@/components/models/make-table'
import { sqlCompletion } from '@/components/notebooks/completions'
import { Answer, AnswerBar, KeepBar, Trouble } from '@/components/query/answer'
import { ColumnFacts } from '@/components/query/column-facts'
import { QueryHistory } from '@/components/query/history'
import { DeleteDialog } from '@/components/query/delete-dialog'
import { NameDialog } from '@/components/query/name-dialog'
import { PinQueryDialog } from '@/components/query/pin-dialog'
import { QueryPreviewStatus } from '@/components/query/preview-status'
import { QueryHeader } from '@/components/query/query-header'
import { SqlEditor } from '@/components/query/sql-editor'
import { RowPane } from '@/components/query/row-pane'
import { isRunning, useQueries, viewOf } from '@/components/query/use-queries'
import { pickTables } from '@/lib/pick-tables'
import { TableTree } from '@/components/tables/table-tree'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { Heading } from '@/components/ui/heading'
import { Listed } from '@/components/ui/listed'
import { Said } from '@/components/ui/notice'
import { SideList } from '@/components/ui/side'
import { Split } from '@/components/ui/split'
import { requirePage, useCan, useCapabilityPage } from '@/lib/capability-pages'
import type { Naming } from '@/components/query/name-dialog'
import type { PickTable } from '@/lib/pick-tables'
import type { QueryResult, SavedScope } from '@/lib/data/api/query'
import type { Queries } from '@/components/query/use-queries'
import type { PickedColumn } from '@/components/tables/table-tree'
import type { ErrorComponentProps } from '@tanstack/react-router'

const appRoute = getRouteApi('/_app')

export const Route = createFileRoute('/_app/query')({
  validateSearch: z.object({
    sql: z
      .string()
      .max(64 * 1024)
      .optional(),
    /** A saved query to open. */
    query: z.string().max(64).optional(),
  }),
  loaderDeps: ({ search: { env, sql, query } }) => ({ env, sql, query }),
  loader: ({ deps: { env }, context }) => {
    requirePage('query', context)
    return getQueryWorkspace({ data: { env } })
  },
  head: () => ({ meta: [{ title: 'Query · phlo' }] }),
  pendingComponent: PageSkeleton,
  errorComponent: QueryUnavailable,
  component: QueryPage,
})

type Loaded = Awaited<ReturnType<typeof getQueryWorkspace>>
type Available = Extract<Loaded, { state: 'available' }>

function QueryUnavailable(props: ErrorComponentProps) {
  const { env } = appRoute.useSearch()
  return (
    <div className="min-h-0 overflow-y-auto p-3 @two/page:p-4">
      <RouteError {...props} />
      <QueryHistory key={env} env={env} />
    </div>
  )
}

function QueryPage() {
  const { env, sql, query } = Route.useSearch()
  const { me } = appRoute.useLoaderData()
  const loaded = Route.useLoaderData()
  const actor = JSON.stringify([me.principal_type, me.subject])
  const cacheKey = queryWorkspaceKey(env, actor)
  if (loaded.state === 'unavailable') {
    const { query_preview: preview, environment } =
      loaded.readiness.capabilities
    return (
      <div className="flex min-h-0 flex-col gap-4 overflow-y-auto p-3 @two/page:p-4">
        <Heading level={1} size="page" data-check="page-problem">
          Queries can’t run here yet
        </Heading>
        <Said tone="info">
          The Query page runs SQL on the lakehouse’s query engine. Fix what is
          listed here, then check again. The rest of Observatory works without
          it.
        </Said>
        <QueryPreviewStatus checks={preview ?? environment ?? []} />
        <QueryHistory key={env} env={env} />
      </div>
    )
  }
  return (
    <Workspace
      key={JSON.stringify([cacheKey, sql, query])}
      loaded={loaded}
      cacheKey={cacheKey}
      actor={actor}
      sql={sql}
      savedId={query}
    />
  )
}

function BelowTables({
  env,
  queries: { tab, saved, saving, openSaved, openText },
  blind,
}: {
  env: string
  queries: Queries
  /** The query engine that can't list its tables. */
  blind?: string
}) {
  const [asked, setAsked] = React.useState(false)
  const lists = [
    { title: 'Your queries', scope: 'user' },
    {
      title: saving.personal ? 'Workspace queries' : 'Saved queries',
      scope: 'workspace',
    },
  ].map((list) => ({
    ...list,
    items: saved.filter(({ scope }) => scope === list.scope),
  }))
  return (
    <>
      {blind ? (
        <Said className="px-2">
          {blind} can’t list its tables. Queries still work.
        </Said>
      ) : null}
      {lists.map(({ title, items }) => (
        <Listed key={title} title={items.length ? title : null}>
          {items.map((item) => (
            <li key={item.id}>
              <Button
                variant="item"
                aria-pressed={tab.saved?.id === item.id}
                title={
                  item.scope === 'workspace' && item.owner
                    ? `${item.name}, saved by ${item.owner}`
                    : item.name
                }
                className="min-h-7 px-2 py-0"
                onClick={() => openSaved(item)}
              >
                <span className="truncate">{item.name}</span>
              </Button>
            </li>
          ))}
        </Listed>
      ))}
      <Fold
        title="What was asked before"
        className="[&>summary]:px-2"
        onToggle={(event) => setAsked(event.currentTarget.open)}
      >
        {asked ? (
          <QueryHistory
            key={env}
            env={env}
            after={
              tab.session?.status === 'completed' ? tab.session.id : undefined
            }
            onOpen={openText}
          />
        ) : null}
      </Fold>
    </>
  )
}

/** What stands beside the answer: a row of it, or a column of a table. */
function useBeside({ tab }: Queries) {
  const [column, setColumn] = React.useState<PickedColumn | null>(null)
  // Nobody picked one yet: a wide screen shows the first row. Null is closed.
  const [row, setRow] = React.useState<number | null>()
  const session = tab.session?.id
  React.useEffect(
    () => setRow((before) => (before === null ? null : undefined)),
    [session],
  )
  const rows = tab.session?.result?.rows.length ?? 0
  const shows = viewOf(tab) === 'results' && !isRunning(tab) && !tab.error
  const at = row === undefined ? 0 : row
  return {
    column,
    setColumn,
    at: shows && at !== null && at < rows ? at : null,
    picked: column !== null || typeof row === 'number',
    pick: (next: number | null) => {
      setColumn(null)
      setRow(next)
    },
  }
}

/** Leaves the room to the answer when there is nothing to say beside it. */
function besideAnswer({
  env,
  beside: { column, setColumn, at, pick },
  result,
  ...asked
}: {
  env: string
  beside: ReturnType<typeof useBeside>
  result?: QueryResult | null
  sql: string
  tables: Array<PickTable>
}) {
  if (column)
    return (
      <ColumnFacts
        key={`${column.table.sql}.${column.name}`}
        env={env}
        column={column}
        onClose={() => setColumn(null)}
      />
    )
  if (at === null || !result) return null
  return <RowPane env={env} result={result} at={at} onPick={pick} {...asked} />
}

/** The questions before a query is saved, renamed or deleted. */
function Asking({
  queries: { tab, saved, saving, save, rename, remove },
  dialog,
  onClose,
}: {
  queries: Queries
  dialog?: string
  onClose: () => void
}) {
  // The last one stays while its dialog closes.
  const [why, setWhy] = React.useState<Naming>('name')
  const naming = (['name', 'copy', 'rename'] as const).find(
    (each) => each === dialog,
  )
  if (naming && naming !== why) setWhy(naming)
  const taken = (name: string, scope: SavedScope) =>
    saved.some(
      (other) =>
        other.scope === scope &&
        other.name.toLowerCase() === name.toLowerCase() &&
        (why === 'copy' || other.id !== tab.saved?.id),
    )
  return (
    <>
      <NameDialog
        why={why}
        name={
          why === 'copy' &&
          taken(tab.name, saving.personal ? 'user' : 'workspace')
            ? `${tab.name}, copy`
            : tab.name
        }
        now={tab.saved?.scope}
        saving={saving}
        taken={taken}
        open={naming !== undefined}
        onClose={onClose}
        onSave={(name, scope) =>
          void (why === 'rename'
            ? rename(name)
            : save(name, { copy: why === 'copy', scope }))
        }
      />
      <DeleteDialog
        name={tab.saved?.name ?? tab.name}
        shared={tab.saved?.scope === 'workspace'}
        open={dialog === 'delete'}
        onClose={onClose}
        onDelete={() => void remove()}
      />
    </>
  )
}

const engineTitle = (
  engine: Available['data']['engines'][number] | undefined,
) => engine?.display_name || engine?.id || 'No query engine'

const noEngine = { can_explain: false, can_write: false }

/** The query to make a model of: the asked one, or the one that filled a new table. */
function toKeep({ name, session }: Queries['tab'], asked: string) {
  const made = session?.change
  if (!made?.query) return { title: name, sql: asked }
  return {
    title: made.target.replace(/^.*\./, ''),
    sql: made.query,
    exists: true,
  }
}

/** As tall as the query, up to two fifths of the screen. */
const editorHeight = (sql: string) =>
  `clamp(130px, ${sql.split('\n').length * 22 + 22}px, 40dvh)`

function Workspace({
  loaded: { data, readiness },
  cacheKey,
  actor,
  sql,
  savedId,
}: {
  loaded: Available
  cacheKey: string
  actor: string
  sql?: string
  savedId?: string
}) {
  const { env } = Route.useSearch()
  const hasNotebooks = Boolean(useCapabilityPage('notebooks'))
  const canMakeModels = useCan('models')('create')
  const engine = data.engines.at(0)
  const engineName = engineTitle(engine)
  const pickable = React.useMemo(
    () => pickTables(data.readable),
    [data.readable],
  )
  const queries = useQueries({
    env,
    actor,
    cacheKey,
    sql,
    savedId,
    tables: pickable,
    saved: data.saved,
    saving: data.saving,
    can: {
      run: useActionPermission('v1_query_submit').allowed,
      explain: useActionPermission('v1_query_explain').allowed,
    },
  })
  const { tab } = queries
  const makeReport = useMakeReport(env)
  const writer = useSqlWriter({
    of: tab.id,
    sql: tab.sql,
    onWrite: queries.write,
  })
  useOpenSql(tab.sql)
  const beside = useBeside(queries)
  const [dialog, setDialog] = React.useState<
    Naming | 'delete' | 'pin' | 'notebook' | 'table'
  >()
  const shut = () => setDialog(undefined)
  const complete = React.useMemo(() => sqlCompletion(env, () => []), [env])
  const checks = readiness.capabilities.query_preview ?? []
  const troubled = checks.some((check) =>
    ['unavailable', 'degraded'].includes(check.state),
  )
  const { can_explain: canExplain, can_write: canWrite } = engine ?? noEngine

  const tables = (
    <TableTree
      env={env}
      tables={pickable}
      truncated={data.readable.truncated}
      act={{ label: 'Look at its rows', run: queries.lookAt }}
      picked={beside.column}
      onColumn={beside.setColumn}
    >
      <BelowTables
        env={env}
        queries={queries}
        blind={engine && !engine.can_browse ? engineName : undefined}
      />
    </TableTree>
  )

  // What the answer on the page came from, not what was typed since.
  const answered = tab.submittedSql ?? tab.sql
  return (
    <>
      {troubled ? <QueryPreviewStatus checks={checks} /> : null}
      <QueryHeader
        queries={queries}
        tables={tables}
        canExplain={canExplain}
        onSave={() => {
          if (!tab.saved) setDialog('name')
          // What someone wrote in a query that isn't theirs to change becomes their own.
          else if (!queries.canChange) setDialog('copy')
          else void queries.save(tab.name)
        }}
        onAsk={setDialog}
      />
      <div className="flex min-h-0 flex-1">
        <SideList name="query" hides aria-label="Tables">
          {tables}
        </SideList>
        <Split
          name="query"
          side="detail"
          from="xl"
          picked={beside.picked}
          list={
            <section
              id={`query-panel-${tab.id}`}
              role="tabpanel"
              aria-labelledby={`query-tab-${tab.id}`}
              className="flex min-h-full min-w-0 flex-col @two/page:h-full @two/page:min-h-0"
            >
              <AskLine key={`ask-${tab.id}`} writer={writer} run="press Run" />
              <div
                className="shrink-0"
                style={{ height: editorHeight(tab.sql) }}
              >
                <SqlEditor
                  key={tab.id}
                  value={tab.sql}
                  onChange={queries.write}
                  onRun={() => void queries.run()}
                  complete={complete}
                  before={writer.before}
                  label={`SQL of ${tab.name}`}
                  className="h-full"
                />
              </div>
              <AnswerBar
                queries={queries}
                engine={engineName}
                canExplain={canExplain}
                canWrite={canWrite}
              />
              <Trouble queries={queries} onCopy={() => setDialog('copy')} />
              <Answer
                queries={queries}
                env={env}
                canWrite={canWrite}
                writer={writer}
                picked={beside.at}
                onPick={beside.pick}
              />
              <KeepBar
                queries={queries}
                onNotebook={
                  hasNotebooks ? () => setDialog('notebook') : undefined
                }
                onReport={
                  makeReport &&
                  (() => makeReport({ title: tab.name, sql: answered }))
                }
                onTable={canMakeModels ? () => setDialog('table') : undefined}
              />
            </section>
          }
          detail={besideAnswer({
            env,
            beside,
            tables: pickable,
            result: tab.session?.result,
            sql: answered,
          })}
        />
      </div>
      <Asking queries={queries} dialog={dialog} onClose={shut} />
      <PinQueryDialog
        env={env}
        session={tab.session}
        open={dialog === 'pin'}
        onOpenChange={(open) => !open && shut()}
        onPinned={queries.pinned}
      />
      <MakeTable
        env={env}
        query={
          dialog === 'table'
            ? { ...toKeep(tab, answered), origin: 'the Query page' }
            : null
        }
        onClose={shut}
      />
      <AddToNotebook
        env={env}
        query={
          dialog === 'notebook' ? { title: tab.name, sql: answered } : null
        }
        onClose={shut}
      />
    </>
  )
}
