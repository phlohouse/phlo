/** Keeps query drafts in this browser session without writing SQL or rows to storage. */
import { restoreQueryView } from './data/api/query-view'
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
  /** What a statement did that brings back no rows. */
  said?: string
  pinnedIncident?: string
  dirty?: boolean
  /** The table it was opened to look at, as "raw.orders". */
  table?: string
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
}

export function clearQueryWorkspacesForOtherActors(actor: string) {
  if (typeof window === 'undefined') return
  for (const [key, value] of workspaces) {
    if (value.actor !== actor) workspaces.delete(key)
  }
}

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
