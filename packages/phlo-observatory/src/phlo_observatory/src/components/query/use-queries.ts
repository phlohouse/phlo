/** The open queries of someone, and what they do with them: run, stop, name, keep and close. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { firstRows, nearTables } from '@/lib/pick-tables'
import { changesRole, keepRole } from '@/lib/data/api/role'
import { readRoleChange } from '@/lib/data/api/core'
import { errorWords } from '@/lib/words'
import {
  applySavedQueryToDraft,
  closeQueryTab,
  isCurrentQueryResponse,
  openQueryTable,
  restoreQueryWorkspace,
  storeQueryWorkspace,
} from '@/lib/query-workspace'
import { restoreQueryView } from '@/lib/data/api/query-view'
import {
  cancelQuery,
  deleteSavedQuery,
  downloadQueryCsv,
  explainQuery,
  getQuerySession,
  saveQuery,
  submitQuery,
} from '@/lib/data/api/query'
import type { PickTable } from '@/lib/pick-tables'
import type { QuerySession, SavedQuery } from '@/lib/data/api/query'
import type { QueryView } from '@/lib/data/api/query-view'
import type { QueryTab } from '@/lib/query-workspace'

export type View = 'results' | 'chart' | 'pivot' | 'plan'

const over = new Set<QuerySession['status']>([
  'completed',
  'failed',
  'cancelled',
])
const freshId = () => `new-${crypto.randomUUID()}`

/** "Query 3": the first number that no open query has. */
export function freeTitle(tabs: Array<Pick<QueryTab, 'name'>>) {
  for (let n = 1; ; n++)
    if (!tabs.some((tab) => tab.name === `Query ${n}`)) return `Query ${n}`
}

function firstTab(sql: string | undefined, tables: Array<PickTable>): QueryTab {
  const table = nearTables(tables, []).tables.at(0) ?? tables.at(0)
  return sql === undefined && table
    ? {
        id: 'new-initial',
        name: table.name,
        sql: firstRows(table),
        mode: 'results',
        table: table.sql,
      }
    : {
        id: 'new-initial',
        name: 'Query 1',
        sql: sql ?? 'select 1',
        mode: 'results',
      }
}

export const isRunning = (tab: QueryTab) =>
  tab.session !== undefined && !over.has(tab.session.status)

export const viewOf = (tab: QueryTab): View =>
  tab.mode === 'plan' ? 'plan' : (tab.view?.view ?? 'results')

function download(text: string, name: string) {
  const url = URL.createObjectURL(
    new Blob([text], { type: 'text/csv;charset=utf-8' }),
  )
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = name
  anchor.click()
  URL.revokeObjectURL(url)
}

export function useQueries({
  env,
  actor,
  cacheKey,
  sql,
  tables,
  saved: loaded,
  can,
}: {
  env: string
  actor: string
  cacheKey: string
  /** What another page asked to open. */
  sql?: string
  tables: Array<PickTable>
  saved: Array<SavedQuery>
  can: { run: boolean; explain: boolean }
}) {
  const router = useRouter()
  const [saved, setSaved] = React.useState(loaded)
  React.useEffect(() => setSaved(loaded), [loaded])
  const [kept] = React.useState(() => {
    const before = sql === undefined ? restoreQueryWorkspace(cacheKey) : null
    if (before) return before
    const tab = firstTab(sql, tables)
    return { tabs: [tab], activeId: tab.id }
  })
  const [tabs, setTabs] = React.useState<Array<QueryTab>>(kept.tabs)
  const [activeId, setActiveId] = React.useState(kept.activeId)
  const [pending, setPending] = React.useState<Array<string>>([])
  const busy = React.useRef(new Set<string>())
  const mounted = React.useRef(true)
  React.useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  const tab = tabs.find((item) => item.id === activeId) ?? tabs[0]
  const patch = React.useCallback(
    (id: string, value: Partial<QueryTab>) =>
      setTabs((items) =>
        items.map((item) => (item.id === id ? { ...item, ...value } : item)),
      ),
    [],
  )

  React.useEffect(() => {
    if (sql === undefined)
      storeQueryWorkspace(cacheKey, actor, { tabs, activeId })
  }, [actor, cacheKey, sql, tabs, activeId])

  React.useEffect(() => {
    const session = tab.session
    if (!session || over.has(session.status)) return
    let wanted = true
    let timer: number
    let wait = 150
    const ask = async () => {
      try {
        const next = await getQuerySession({ data: { env, id: session.id } })
        if (!isCurrentQueryResponse(wanted, env, next.env)) return
        patch(tab.id, { session: next, error: next.error ?? undefined })
        // Most answers come at once, and the slow ones are asked for less often.
        wait = Math.min(wait * 1.5, 1500)
        if (!over.has(next.status)) timer = window.setTimeout(ask, wait)
        // The list of tables and what they hold may not be the same now.
        else if (next.said) void router.invalidate()
      } catch (error) {
        if (!wanted) return
        patch(tab.id, { error: errorWords(error) })
        timer = window.setTimeout(ask, 1500)
      }
    }
    timer = window.setTimeout(ask, wait)
    return () => {
      wanted = false
      window.clearTimeout(timer)
    }
  }, [env, patch, router, tab.id, tab.session?.id])

  /** Does one thing at a time with a query, and keeps what went wrong with it. */
  const withTab = async (id: string, work: () => Promise<void>) => {
    if (busy.current.has(id)) return
    busy.current.add(id)
    setPending((items) => [...items, id])
    try {
      await work()
    } catch (error) {
      if (mounted.current) patch(id, { error: errorWords(error) })
    } finally {
      busy.current.delete(id)
      setPending((items) => items.filter((item) => item !== id))
    }
  }

  const start = (item: QueryTab, mode: QueryTab['mode'] = 'results') => {
    const mayStart =
      changesRole(item.sql) || (mode === 'plan' ? can.explain : can.run)
    if (!mayStart || isRunning(item)) return Promise.resolve()
    return withTab(item.id, async () => {
      if (changesRole(item.sql)) {
        const { role } = await readRoleChange({ data: { sql: item.sql } })
        keepRole(role)
        patch(item.id, {
          submittedSql: item.sql,
          session: undefined,
          error: undefined,
          said: role
            ? `You work as ${role} now, on every page.`
            : 'All your roles count now, on every page.',
        })
        await router.invalidate()
        return
      }
      patch(item.id, {
        said: undefined,
        mode,
        submittedSql: item.sql,
        session: undefined,
        error: undefined,
        pinnedIncident: undefined,
      })
      const session = await (mode === 'plan' ? explainQuery : submitQuery)({
        data: { env, sql: item.sql },
      })
      if (isCurrentQueryResponse(mounted.current, env, session.env))
        // One that failed at once is over, so nobody asks again how it went.
        patch(item.id, { session, error: session.error ?? undefined })
    })
  }

  const add = (item: QueryTab) => {
    setTabs((items) => [...items, item])
    setActiveId(item.id)
  }

  const lookAt = (table: PickTable) => {
    const next = openQueryTable({ tabs, activeId }, table, freshId())
    setTabs(next.tabs)
    setActiveId(next.activeId)
    const opened = next.tabs.find((item) => item.id === next.activeId)
    if (opened && !opened.session) void start(opened)
  }

  const openSaved = (query: SavedQuery) => {
    if (tabs.some((item) => item.id === query.id)) setActiveId(query.id)
    else
      add({
        id: query.id,
        name: query.name,
        sql: query.sql,
        saved: query,
        mode: 'results',
        view: restoreQueryView(query.metadata),
      })
  }

  const shutTab = (id: string) => {
    const shut = closeQueryTab<QueryTab>(tabs, activeId, id, () => ({
      id: freshId(),
      name: 'Query 1',
      sql: '',
      mode: 'results',
    }))
    setTabs(shut.tabs)
    setActiveId(shut.activeId)
  }

  const save = (name: string) =>
    withTab(tab.id, async () => {
      const draft = { ...tab, name }
      const query = await saveQuery({
        data: {
          env,
          id: tab.saved?.id,
          version: tab.saved?.version,
          name,
          sql: tab.sql,
          view: tab.view,
          idempotencyKey: crypto.randomUUID(),
        },
      })
      setSaved((items) => [
        ...items.filter((item) => item.id !== query.id),
        query,
      ])
      setTabs((items) =>
        items.map((item) =>
          item.id === tab.id
            ? applySavedQueryToDraft({ ...item, name }, query, draft)
            : item,
        ),
      )
      setActiveId(query.id)
    })

  const remove = () =>
    withTab(tab.id, async () => {
      if (!tab.saved) return
      const { id, version } = tab.saved
      await deleteSavedQuery({
        data: { env, id, version, idempotencyKey: crypto.randomUUID() },
      })
      setSaved((items) => items.filter((item) => item.id !== id))
      shutTab(tab.id)
    })

  const stop = async () => {
    const before = tab.session
    if (!before) return
    patch(tab.id, {
      error: undefined,
      session: { ...before, status: 'cancelling' },
    })
    try {
      const session = await cancelQuery({ data: { env, id: before.id } })
      if (isCurrentQueryResponse(mounted.current, env, session.env))
        patch(tab.id, { session })
    } catch (error) {
      patch(tab.id, { session: before, error: errorWords(error) })
    }
  }

  const csv = async () => {
    if (!tab.session) return
    try {
      const text = await downloadQueryCsv({ data: { env, id: tab.session.id } })
      if (mounted.current) download(text, `${tab.name}.csv`)
    } catch (error) {
      if (mounted.current) patch(tab.id, { error: errorWords(error) })
    }
  }

  const show = (view: View) => {
    if (view === 'plan') return void start(tab, 'plan')
    patch(tab.id, { view: { ...restoreQueryView(), ...tab.view, view } })
    if (tab.mode !== 'plan') return
    // Only what has a plan is a query for sure. Other SQL can change tables, so it
    // waits for Run.
    if (tab.session?.result && tab.sql === tab.submittedSql) void start(tab)
    else patch(tab.id, { mode: 'results', error: undefined })
  }

  return {
    tabs,
    tab,
    saved,
    isPending: pending.includes(tab.id),
    select: setActiveId,
    write: (text: string) => patch(tab.id, { sql: text, dirty: true }),
    shape: (view: QueryView) => patch(tab.id, { view, dirty: true }),
    pinned: (id: string) => patch(tab.id, { pinnedIncident: id }),
    addNew: () =>
      add({ id: freshId(), name: freeTitle(tabs), sql: '', mode: 'results' }),
    run: () => start(tab),
    lookAt,
    openSaved,
    close: () => {
      if (
        !tab.dirty ||
        window.confirm(`Close “${tab.name}” without saving it?`)
      )
        shutTab(tab.id)
    },
    save,
    remove,
    stop,
    csv,
    show,
  }
}
export type Queries = ReturnType<typeof useQueries>
