/**
 * Keeps the open queries of someone. Rows stay in memory and go with the page. The SQL is also
 * kept in this browser tab, so that a reload loses nothing. It goes with the tab, or when
 * somebody else signs in.
 */
import { z } from 'zod'
import { queryViewSchema, restoreQueryView } from './data/api/query-view'
import { firstRows } from './pick-tables'
import type { PickTable } from './pick-tables'
import type { QueryView } from './data/api/query-view'
import type { QuerySession, SavedQuery } from './data/api/query'

export type QueryTab = {
  id: string
  view?: QueryView
  name: string
  sql: string
  saved?: SavedQuery
  session?: QuerySession
  submittedSql?: string
  mode: 'results' | 'plan'
  error?: string
  /** What went wrong around the query: saving, deleting or downloading it. */
  trouble?: { words: string; saved?: 'changed' | 'gone' }
  /** All its rows are on their way to a file. */
  fetching?: boolean
  /** What a statement did that brings back no rows. */
  said?: string
  pinnedIncident?: string
  dirty?: boolean
  /** The table it was opened to look at, as "raw.orders". */
  table?: string
  /** The SQL of the link that opened it. */
  link?: string
}

export type QueryWorkspace<T> = {
  tabs: Array<T>
  activeId: string
}

const workspaces = new Map<
  string,
  { actor: string; workspace: QueryWorkspace<QueryTab> }
>()

export function queryWorkspaceKey(env: string, actor: string) {
  return JSON.stringify([env, actor])
}

/** Goes to the tab that is there already, or puts it behind the others. */
export function withQueryTab(
  workspace: QueryWorkspace<QueryTab> | undefined,
  tab: QueryTab,
  same: (tab: QueryTab) => boolean,
): QueryWorkspace<QueryTab> {
  const tabs = workspace?.tabs ?? []
  const there = tabs.find(same)
  return {
    tabs: there ? tabs : [...tabs, tab],
    activeId: (there ?? tab).id,
  }
}

const drafts = 'phlo-query-drafts:'
const draftSchema = z.object({
  actor: z.string(),
  activeId: z.string(),
  tabs: z
    .array(
      z.object({
        id: z.string(),
        name: z.string(),
        sql: z.string(),
        dirty: z.boolean().optional(),
        table: z.string().optional(),
        link: z.string().optional(),
        view: queryViewSchema.optional(),
        saved: z
          .custom<SavedQuery>(
            (value) => typeof value === 'object' && value !== null,
          )
          .optional(),
      }),
    )
    .min(1),
})

/** The SQL of the open queries, without anything that came back from them. */
function draftsOf(actor: string, { tabs, activeId }: QueryWorkspace<QueryTab>) {
  return JSON.stringify({
    actor,
    activeId,
    tabs: tabs.map(({ id, name, sql, dirty, table, link, view, saved }) => ({
      id,
      name,
      sql,
      dirty,
      table,
      link,
      view,
      saved,
    })),
  })
}

/** The open queries from before a reload. */
export function restoreQueryDrafts(
  key: string,
  actor: string,
): QueryWorkspace<QueryTab> | undefined {
  if (typeof window === 'undefined') return
  try {
    const kept = draftSchema.parse(
      JSON.parse(window.sessionStorage.getItem(drafts + key) ?? 'null'),
    )
    if (kept.actor !== actor) return
    return {
      activeId: kept.activeId,
      tabs: kept.tabs.map((tab) => ({ ...tab, mode: 'results' })),
    }
  } catch {
    // Nothing was kept, or this browser keeps nothing.
    return
  }
}

function forgetDrafts(actor: string) {
  try {
    for (const key of Object.keys(window.sessionStorage))
      if (key.startsWith(drafts)) {
        const kept = draftSchema.safeParse(
          JSON.parse(window.sessionStorage.getItem(key) ?? 'null'),
        )
        if (!kept.success || kept.data.actor !== actor)
          window.sessionStorage.removeItem(key)
      }
  } catch {
    // This browser keeps nothing, so there is nothing to forget.
  }
}

/** Goes to the tab that looks at the table, or opens one. */
export function openQueryTable(
  workspace: QueryWorkspace<QueryTab>,
  table: PickTable,
  id: string,
): QueryWorkspace<QueryTab> {
  const existing = workspace.tabs.find((tab) => tab.table === table.sql)
  return {
    tabs: existing
      ? workspace.tabs
      : [
          ...workspace.tabs,
          {
            id,
            name: table.name,
            sql: firstRows(table),
            mode: 'results',
            table: table.sql,
          },
        ],
    activeId: existing?.id ?? id,
  }
}

export function isCurrentQueryResponse(
  active: boolean,
  env: string,
  responseEnv: string,
) {
  return active && responseEnv === env
}

export function queryDraftChangedSinceAttempt(
  tab: Pick<QueryTab, 'sql' | 'submittedSql'>,
) {
  return tab.submittedSql !== undefined && tab.sql !== tab.submittedSql
}

export function restoreQueryWorkspace(key: string) {
  if (typeof window === 'undefined') return undefined
  return workspaces.get(key)?.workspace
}

export function storeQueryWorkspace(
  key: string,
  actor: string,
  workspace: QueryWorkspace<QueryTab>,
) {
  if (typeof window === 'undefined') return
  workspaces.set(key, { actor, workspace })
  try {
    window.sessionStorage.setItem(drafts + key, draftsOf(actor, workspace))
  } catch {
    // It is full or turned off. The page still asks before it lets work go.
  }
}

export function clearQueryWorkspacesForOtherActors(actor: string) {
  if (typeof window === 'undefined') return
  for (const [key, value] of workspaces) {
    if (value.actor !== actor) workspaces.delete(key)
  }
  forgetDrafts(actor)
}

/** Lets go of the rows. The SQL stays for a reload. */
export function clearQueryWorkspaces() {
  if (typeof window === 'undefined') return
  workspaces.clear()
}

export function renameQueryTab(
  tab: { name: string },
  value: string,
  save: boolean,
) {
  const name = value.trim()
  return save && name && name !== tab.name ? { name, dirty: true } : {}
}

export function closeQueryTab<T extends { id: string }>(
  tabs: Array<T>,
  activeId: string,
  closingId: string,
  createFallback: () => T,
) {
  const index = tabs.findIndex((tab) => tab.id === closingId)
  const remaining = tabs.filter((tab) => tab.id !== closingId)
  const active = tabs[index]
  const nextTabs = remaining.length ? remaining : [createFallback()]
  const nextActive =
    activeId !== closingId
      ? activeId
      : (remaining[Math.max(0, index - 1)] ?? nextTabs[0]).id
  return { tabs: nextTabs, activeId: nextActive, closed: active }
}

export function nextQueryTabFocus(key: string, count: number, current: number) {
  if (!count) return -1
  if (key === 'Home') return 0
  if (key === 'End') return count - 1
  if (key === 'ArrowRight') return (current + 1) % count
  if (key === 'ArrowLeft') return (current - 1 + count) % count
  return current
}

/** Commits saved identity/version while retaining edits made after the request started. */
export function applySavedQueryToDraft(
  current: QueryTab,
  saved: SavedQuery,
  submitted: Pick<QueryTab, 'sql' | 'name' | 'view'>,
): QueryTab {
  const unchanged =
    current.sql === submitted.sql &&
    current.name === submitted.name &&
    JSON.stringify(current.view) === JSON.stringify(submitted.view)
  const identity = { id: saved.id, saved }
  return unchanged
    ? {
        ...current,
        ...identity,
        sql: saved.sql,
        name: saved.name,
        view: restoreQueryView(saved.metadata),
        dirty: false,
      }
    : { ...current, ...identity, dirty: true }
}
