/** The open queries of someone, and what they do with them: run, stop, name, keep and close. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { firstRows, nearTables } from '@/lib/pick-tables'
import { changesRole, keepRole } from '@/lib/data/api/role'
import { readRoleChange } from '@/lib/data/api/core'
import { counted, errorWords } from '@/lib/words'
import {
  applySavedQueryToDraft,
  closeQueryTab,
  isCurrentQueryResponse,
  openQueryTable,
  restoreQueryDrafts,
  restoreQueryWorkspace,
  storeQueryWorkspace,
  withQueryTab,
} from '@/lib/query-workspace'
import { restoreQueryView } from '@/lib/data/api/query-view'
import {
  cancelQuery,
  deleteSavedQuery,
  downloadQueryCsv,
  explainQuery,
  followQuery,
  getSavedQueries,
  keepQuery,
  submitQuery,
  submitWholeQuery,
} from '@/lib/data/api/query'
import type { PickTable } from '@/lib/pick-tables'
import type {
  QuerySession,
  SavedQuery,
  SavedScope,
  SavingRights,
} from '@/lib/data/api/query'
import type { QueryView } from '@/lib/data/api/query-view'
import type { QueryTab, QueryWorkspace } from '@/lib/query-workspace'

export type View = 'results' | 'chart' | 'pivot' | 'plan'

const over = new Set<QuerySession['status']>([
  'completed',
  'failed',
  'cancelled',
])
const freshId = () => `new-${crypto.randomUUID()}`
/** So often in a row a question about a running query may go unanswered. */
const mostMisses = 5
const lost =
  'phlo’s API started again while this ran, so its answer is gone. Run it again.'

const pause = (ms: number) =>
  new Promise((resolve) => window.setTimeout(resolve, ms))

const asksForPlan = (sql: string) => /^\s*explain\b/i.test(sql)

/** "Query 3": the first number that no open query has. */
export function freeTitle(tabs: Array<Pick<QueryTab, 'name'>>) {
  for (let n = 1; ; n++)
    if (!tabs.some((tab) => tab.name === `Query ${n}`)) return `Query ${n}`
}

function firstTab(tables: Array<PickTable>): QueryTab {
  const table = nearTables(tables, []).tables.at(0) ?? tables.at(0)
  return table
    ? {
        id: 'new-initial',
        name: table.name,
        sql: firstRows(table),
        mode: 'results',
        table: table.sql,
      }
    : { id: 'new-initial', name: 'Query 1', sql: 'select 1', mode: 'results' }
}

const savedTab = (query: SavedQuery): QueryTab => ({
  id: query.id,
  name: query.name,
  sql: query.sql,
  saved: query,
  mode: 'results',
  view: restoreQueryView(query.metadata),
})

/** What the page starts with: what was open, and what a link asks for in front of it. */
function begin(
  open: QueryWorkspace<QueryTab> | undefined,
  {
    sql,
    savedId,
    saved,
    tables,
  }: {
    sql?: string
    savedId?: string
    saved: Array<SavedQuery>
    tables: Array<PickTable>
  },
): QueryWorkspace<QueryTab> {
  const found = saved.find(({ id }) => id === savedId)
  if (found)
    return withQueryTab(open, savedTab(found), (tab) => tab.id === found.id)
  if (sql !== undefined) {
    const id = open ? freshId() : 'new-initial'
    const name = freeTitle(open?.tabs ?? [])
    return withQueryTab(
      open,
      { id, name, sql, link: sql, mode: 'results' },
      (tab) => tab.link === sql,
    )
  }
  if (open) return open
  const tab = firstTab(tables)
  return { tabs: [tab], activeId: tab.id }
}

/** What someone wrote and did not save. */
const unsaved = (tab: QueryTab) => Boolean(tab.dirty && tab.sql.trim())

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

/** Runs a query again with all its rows. Null when nobody waits for them any more. */
async function wholeAnswer(env: string, sql: string, wanted: () => boolean) {
  let now = await submitWholeQuery({ data: { env, sql } })
  for (let wait = 300; !over.has(now.status); wait *= 1.3) {
    await pause(Math.min(wait, 1500))
    if (!wanted()) {
      void cancelQuery({ data: { env, id: now.id } })
      return null
    }
    const next = await followQuery({ data: { env, id: now.id } })
    if (!next) throw new Error(lost)
    now = next
  }
  if (!now.result)
    throw new Error(now.error ?? 'The rows did not come. Try it again.')
  return now
}

export function useQueries({
  env,
  actor,
  cacheKey,
  sql,
  savedId,
  tables,
  saved: loaded,
  saving,
  can,
}: {
  env: string
  actor: string
  cacheKey: string
  /** What another page asked to open. */
  sql?: string
  /** The saved query that another page asked to open. */
  savedId?: string
  tables: Array<PickTable>
  saved: Array<SavedQuery>
  saving: SavingRights
  can: { run: boolean; explain: boolean }
}) {
  const router = useRouter()
  const [saved, setSaved] = React.useState(loaded)
  React.useEffect(() => setSaved(loaded), [loaded])
  const asked = { sql, savedId, saved: loaded, tables }
  const [kept] = React.useState(() => {
    const before = restoreQueryWorkspace(cacheKey)
    return { ...begin(before, asked), inMemory: before !== undefined }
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

  // The server knows nothing of what this browser kept, so it is put back after the first look.
  const restored = React.useRef(kept.inMemory)
  React.useEffect(() => {
    if (restored.current) return
    restored.current = true
    const before = restoreQueryDrafts(cacheKey, actor)
    if (!before) return
    const next = begin(before, asked)
    setTabs(next.tabs)
    setActiveId(next.activeId)
  }, [])
  React.useEffect(
    () => storeQueryWorkspace(cacheKey, actor, { tabs, activeId }),
    [actor, cacheKey, tabs, activeId],
  )

  // A reload keeps the SQL, but nobody can tell it from closing the tab, which does not.
  const wouldLose = tabs.some(unsaved)
  React.useEffect(() => {
    if (!wouldLose) return
    const ask = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [wouldLose])

  React.useEffect(() => {
    const session = tab.session
    if (!session || over.has(session.status)) return
    let wanted = true
    let timer: number
    let wait = 150
    let misses = 0
    const giveUp = (words: string) =>
      patch(tab.id, {
        session: { ...session, status: 'failed', error: words },
        error: words,
      })
    const ask = async () => {
      try {
        const next = await followQuery({ data: { env, id: session.id } })
        if (!wanted) return
        if (!next) return giveUp(lost)
        if (!isCurrentQueryResponse(wanted, env, next.env)) return
        misses = 0
        patch(tab.id, { session: next, error: next.error ?? undefined })
        // Most answers come at once, and the slow ones are asked for less often.
        wait = Math.min(wait * 1.5, 1500)
        if (!over.has(next.status)) timer = window.setTimeout(ask, wait)
        // The list of tables and what they hold may not be the same now.
        else if (next.said) void router.invalidate()
      } catch (error) {
        if (!wanted) return
        misses += 1
        if (misses >= mostMisses) return giveUp(errorWords(error))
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
  const withTab = async (
    id: string,
    work: () => Promise<void>,
    wrong: (words: string) => Partial<QueryTab> = (error) => ({ error }),
  ) => {
    if (busy.current.has(id)) return
    busy.current.add(id)
    setPending((items) => [...items, id])
    try {
      await work()
    } catch (error) {
      if (mounted.current) patch(id, wrong(errorWords(error)))
    } finally {
      busy.current.delete(id)
      setPending((items) => items.filter((item) => item !== id))
    }
  }

  /** Saves, deletes or downloads. The answer on the page stays when that fails. */
  const around = (id: string, work: () => Promise<void>) => {
    patch(id, { trouble: undefined })
    return withTab(id, work, (words) => ({ trouble: { words } }))
  }

  const start = (item: QueryTab, wanted: QueryTab['mode'] = 'results') => {
    if (!item.sql.trim()) {
      patch(item.id, {
        error: 'Write some SQL first.',
        session: undefined,
        said: undefined,
        submittedSql: item.sql,
      })
      return Promise.resolve()
    }
    const mode = asksForPlan(item.sql) && can.explain ? 'plan' : wanted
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
        trouble: undefined,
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
    else add(savedTab(query))
  }

  /** Opens SQL from the list of what was asked before. */
  const openText = (text: string) => {
    const next = withQueryTab(
      { tabs, activeId },
      { id: freshId(), name: freeTitle(tabs), sql: text, mode: 'results' },
      (item) => item.sql === text,
    )
    setTabs(next.tabs)
    setActiveId(next.activeId)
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

  /** Puts a query in the list of saved ones, in the place of what it was before. */
  const list = (query: SavedQuery) =>
    setSaved((items) => [
      ...items.filter((item) => item.id !== query.id),
      query,
    ])

  const refused = (now: 'changed' | 'gone') =>
    patch(tab.id, {
      trouble: {
        saved: now,
        words:
          now === 'gone'
            ? 'Not saved. This saved query is not here any more.'
            : 'Not saved. Someone else changed this query after you opened it.',
      },
    })

  /** Saves the query, or a copy of it that leaves the saved one as it is. */
  const save = (
    name: string,
    { copy = false, scope }: { copy?: boolean; scope?: SavedScope } = {},
  ) =>
    around(tab.id, async () => {
      const draft = { ...tab, name }
      const before = copy ? undefined : tab.saved
      const outcome = await keepQuery({
        data: {
          env,
          id: before?.id,
          version: before?.version,
          name,
          sql: tab.sql,
          view: tab.view,
          scope,
          idempotencyKey: crypto.randomUUID(),
        },
      })
      if (outcome.state !== 'saved') return refused(outcome.state)
      const { query } = outcome
      list(query)
      setTabs((items) =>
        items.map((item) =>
          item.id === tab.id
            ? applySavedQueryToDraft({ ...item, name }, query, draft)
            : item,
        ),
      )
      setActiveId(query.id)
    })

  /** Changes the saved query itself, and leaves what was written in it since unsaved. */
  const settle = (
    before: SavedQuery,
    { name = before.name, scope }: { name?: string; scope?: SavedScope },
  ) =>
    around(tab.id, async () => {
      const outcome = await keepQuery({
        data: {
          env,
          id: before.id,
          version: before.version,
          name,
          sql: before.sql,
          view: restoreQueryView(before.metadata),
          scope,
          idempotencyKey: crypto.randomUUID(),
        },
      })
      if (outcome.state !== 'saved') return refused(outcome.state)
      list(outcome.query)
      patch(tab.id, { name, saved: outcome.query })
    })

  const rename = (name: string) => {
    if (tab.saved) return settle(tab.saved, { name })
    patch(tab.id, { name })
    return Promise.resolve()
  }

  /** Gives a query of one's own to everyone here, or takes it back. */
  const share = (scope: SavedScope) =>
    tab.saved ? settle(tab.saved, { scope }) : Promise.resolve()

  /** Opens what someone else saved, and keeps one's own text beside it. */
  const openTheirs = () =>
    around(tab.id, async () => {
      const now = await getSavedQueries({ data: { env } })
      setSaved(now)
      const theirs = now.find(({ id }) => id === tab.saved?.id)
      if (!theirs) return refused('gone')
      const mine = freshId()
      setTabs((items) =>
        items.flatMap((item) =>
          item.id === tab.id
            ? [
                savedTab(theirs),
                {
                  ...item,
                  id: mine,
                  name: `${item.name}, my text`,
                  saved: undefined,
                  trouble: undefined,
                  dirty: true,
                },
              ]
            : [item],
        ),
      )
      setActiveId(theirs.id)
    })

  const remove = () =>
    around(tab.id, async () => {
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

  /** Puts the rows in a file: the ones on the page, or all that the query has. */
  const csv = async (whole = false) => {
    const { name, session, submittedSql } = tab
    if (!session || tab.fetching) return
    // Saving can give the tab another id while the rows come.
    const patchIt = (value: Partial<QueryTab>) =>
      setTabs((items) =>
        items.map((item) =>
          item.session?.id === session.id || item.id === tab.id
            ? { ...item, ...value }
            : item,
        ),
      )
    patchIt({ trouble: undefined, fetching: true })
    try {
      const from =
        whole && submittedSql
          ? await wholeAnswer(env, submittedSql, () => mounted.current)
          : session
      if (!from) return
      const text = await downloadQueryCsv({ data: { env, id: from.id } })
      if (!mounted.current) return
      download(text, `${name}.csv`)
      if (whole && from.result?.has_more)
        patchIt({
          trouble: {
            words: `The file has the first ${counted(from.result.rows.length, 'row')}. There are more.`,
          },
        })
    } catch (error) {
      if (mounted.current)
        patchIt({
          trouble: { words: `Not downloaded. ${errorWords(error)}` },
        })
    } finally {
      if (mounted.current) patchIt({ fetching: undefined })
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
    openText,
    close: () => {
      if (
        !tab.dirty ||
        window.confirm(`Close “${tab.name}” without saving it?`)
      )
        shutTab(tab.id)
    },
    save,
    rename,
    share,
    saving,
    /** Whether the saved query in front is this person's to change. */
    canChange: tab.saved?.scope === 'user' || saving.canShare,
    openTheirs,
    forgive: () => patch(tab.id, { trouble: undefined }),
    remove,
    stop,
    csv,
    show,
  }
}
export type Queries = ReturnType<typeof useQueries>
