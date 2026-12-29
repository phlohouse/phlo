/** Verifies query drafts, tabs, and responses remain scoped to their workspace. */
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  applySavedQueryToDraft,
  clearQueryWorkspaces,
  clearQueryWorkspacesForOtherActors,
  closeQueryTab,
  isCurrentQueryResponse,
  nextQueryTabFocus,
  openQueryTable,
  queryDraftChangedSinceAttempt,
  queryWorkspaceKey,
  renameQueryTab,
  restoreQueryDrafts,
  restoreQueryWorkspace,
  storeQueryWorkspace,
} from './query-workspace'
import { queryViewSchema, savedQueryMetadata } from './data/api/query-view'
import type { QueryTab } from './query-workspace'
import type { SavedQuery } from './data/api/query'

const tab = (id: string, sql: string): QueryTab => ({
  id,
  name: `Query ${id}`,
  sql,
  mode: 'results',
})

afterEach(() => vi.unstubAllGlobals())

describe('query workspace', () => {
  it('restores drafts only for the same environment and actor', () => {
    vi.stubGlobal('window', {})
    const key = queryWorkspaceKey('prod', 'qa-user')
    const workspace = {
      tabs: [tab('one', 'SELECT 42')],
      activeId: 'one',
    }
    storeQueryWorkspace(key, 'qa-user', workspace)

    expect(restoreQueryWorkspace(key)).toEqual(workspace)
    expect(restoreQueryWorkspace(queryWorkspaceKey('staging', 'qa-user'))).toBe(
      undefined,
    )
    expect(restoreQueryWorkspace(queryWorkspaceKey('prod', 'other-user'))).toBe(
      undefined,
    )
  })

  it('never reads or retains drafts during server rendering', () => {
    const key = queryWorkspaceKey('prod', 'server-user')
    storeQueryWorkspace(key, 'server-user', {
      tabs: [tab('private', 'SELECT secret')],
      activeId: 'private',
    })
    expect(restoreQueryWorkspace(key)).toBeUndefined()

    vi.stubGlobal('window', {})
    expect(restoreQueryWorkspace(key)).toBeUndefined()
  })

  it('keeps the SQL and never the rows for a reload of the same person', () => {
    const kept = new Map<string, string>()
    const sessionStorage = {
      getItem: (key: string) => kept.get(key) ?? null,
      setItem: (key: string, value: string) => void kept.set(key, value),
      removeItem: (key: string) => void kept.delete(key),
    }
    vi.stubGlobal('window', {
      sessionStorage: new Proxy(sessionStorage, {
        ownKeys: () => [...kept.keys()],
        getOwnPropertyDescriptor: () => ({
          enumerable: true,
          configurable: true,
        }),
      }),
    })
    const session = { result: { rows: [{ name: 'a private row' }] } }
    storeQueryWorkspace('key', 'me', {
      tabs: [
        {
          ...tab('one', 'SELECT 42'),
          dirty: true,
          session: session as unknown as QueryTab['session'],
        },
      ],
      activeId: 'one',
    })
    clearQueryWorkspaces()
    expect([...kept.values()].join()).not.toContain('a private row')
    expect(restoreQueryDrafts('key', 'me')).toMatchObject({
      tabs: [{ sql: 'SELECT 42', dirty: true }],
      activeId: 'one',
    })
    expect(restoreQueryDrafts('key', 'someone else')).toBeUndefined()
    clearQueryWorkspacesForOtherActors('someone else')
    expect(kept.size).toBe(0)
  })

  it('drops cached SQL for actors other than the authenticated shell identity', () => {
    vi.stubGlobal('window', {})
    const oldActor = JSON.stringify(['user', 'same-subject'])
    const currentActor = JSON.stringify(['service', 'same-subject'])
    const oldKey = queryWorkspaceKey('prod', oldActor)
    const currentKey = queryWorkspaceKey('staging', currentActor)
    storeQueryWorkspace(oldKey, oldActor, {
      tabs: [tab('old', 'SELECT old')],
      activeId: 'old',
    })
    storeQueryWorkspace(currentKey, currentActor, {
      tabs: [tab('current', 'SELECT current')],
      activeId: 'current',
    })

    clearQueryWorkspacesForOtherActors(currentActor)

    expect(restoreQueryWorkspace(oldKey)).toBeUndefined()
    expect(restoreQueryWorkspace(currentKey)?.tabs[0]?.sql).toBe(
      'SELECT current',
    )
    clearQueryWorkspaces()
    expect(restoreQueryWorkspace(currentKey)).toBeUndefined()
  })

  it('moves tab focus with wraparound and Home/End', () => {
    expect(nextQueryTabFocus('ArrowRight', 3, 2)).toBe(0)
    expect(nextQueryTabFocus('ArrowLeft', 3, 0)).toBe(2)
    expect(nextQueryTabFocus('Home', 3, 2)).toBe(0)
    expect(nextQueryTabFocus('End', 3, 0)).toBe(2)
    expect(nextQueryTabFocus('Enter', 3, 1)).toBe(1)
  })

  it('ignores responses after unmount or from a different environment', () => {
    expect(isCurrentQueryResponse(true, 'prod', 'prod')).toBe(true)
    expect(isCurrentQueryResponse(true, 'prod', 'staging')).toBe(false)
    expect(isCurrentQueryResponse(false, 'prod', 'prod')).toBe(false)
  })

  it('marks previous attempts stale only when their submitted SQL differs', () => {
    expect(queryDraftChangedSinceAttempt(tab('new', 'SELECT 7'))).toBe(false)
    const attempted = {
      ...tab('attempted', 'SELECT 7'),
      submittedSql: 'SELECT 7',
    }
    const renamed = { ...attempted, dirty: true }
    expect(queryDraftChangedSinceAttempt(renamed)).toBe(false)
    expect(
      queryDraftChangedSinceAttempt({ ...attempted, sql: 'SELECT 9' }),
    ).toBe(true)
    expect(queryDraftChangedSinceAttempt({ ...attempted, sql: '' })).toBe(true)
    expect(
      queryDraftChangedSinceAttempt({
        ...attempted,
        submittedSql: 'SELECT 9',
        sql: 'SELECT 9',
      }),
    ).toBe(false)
  })

  it('opens a table once and leaves the other tabs alone', () => {
    const draft = { ...tab('draft', 'SELECT private_value'), dirty: true }
    const orders = {
      sql: 'silver.orders',
      schema: 'silver',
      name: 'orders',
      asset: null,
      domain: null,
      description: null,
      uses: 0,
    }
    const opened = openQueryTable(
      { tabs: [draft], activeId: draft.id },
      orders,
      'new',
    )
    expect(opened.activeId).toBe('new')
    expect(opened.tabs[0]).toEqual(draft)
    expect(opened.tabs[1]).toMatchObject({
      name: 'orders',
      sql: 'select *\nfrom silver.orders\nlimit 100',
    })
    const edited = {
      tabs: opened.tabs.map((item) => ({ ...item, sql: 'SELECT edited' })),
      activeId: draft.id,
    }
    const again = openQueryTable(edited, orders, 'unused')
    expect(again.tabs).toBe(edited.tabs)
    expect(again.activeId).toBe('new')
  })

  it('renames without changing the SQL or any execution state', () => {
    const savedTab = { ...tab('saved', 'SELECT 1'), name: 'Old name' }
    expect(renameQueryTab(savedTab, '  Revenue by month  ', true)).toEqual({
      name: 'Revenue by month',
      dirty: true,
    })
    expect(renameQueryTab(savedTab, '   ', true)).toEqual({})
    expect(renameQueryTab(savedTab, 'New name', false)).toEqual({})
  })

  it('selects a neighbour when closing the active tab and supports the last tab', () => {
    const tabs = [tab('a', ''), tab('b', ''), tab('c', '')]
    expect(closeQueryTab(tabs, 'b', 'b', () => tab('fresh', ''))).toMatchObject(
      {
        tabs: [tab('a', ''), tab('c', '')],
        activeId: 'a',
        closed: tab('b', ''),
      },
    )
    expect(
      closeQueryTab([tab('a', '')], 'a', 'a', () => tab('fresh', '')),
    ).toMatchObject({
      tabs: [tab('fresh', '')],
      activeId: 'fresh',
      closed: tab('a', ''),
    })
  })
})

describe('saving query drafts', () => {
  const saved = (
    view = queryViewSchema.parse({ view: 'chart', group: 'product' }),
  ): SavedQuery => ({
    scope: 'user',
    owner: 'me',
    id: 'saved-id',
    env: 'sandbox',
    nessie_ref: 'main',
    name: 'Potency',
    sql: 'SELECT potency FROM gold.qc',
    version: 2,
    created_at: '',
    updated_at: '',
    metadata: savedQueryMetadata(view),
  })

  it('retains newer SQL and chart edits when a pending save completes', async () => {
    const submitted: QueryTab = {
      ...tab('draft', 'SELECT potency FROM gold.qc'),
      name: 'Potency',
      view: queryViewSchema.parse({ view: 'chart', group: 'product' }),
      dirty: true,
    }
    let current = submitted
    let finish!: (value: SavedQuery) => void
    const response = new Promise<SavedQuery>((resolve) => {
      finish = resolve
    })
    const completion = response.then((value) => {
      current = applySavedQueryToDraft(current, value, submitted)
    })
    current = {
      ...current,
      sql: 'SELECT revised FROM gold.qc',
      view: { ...submitted.view!, operation: 'max', type: 'bar' },
    }
    finish(saved())
    await completion
    expect(current).toMatchObject({
      id: 'saved-id',
      saved: { version: 2 },
      sql: 'SELECT revised FROM gold.qc',
      view: { operation: 'max', type: 'bar' },
      dirty: true,
    })
  })

  it('accepts saved canonical fields only when the submitted draft is still current', () => {
    const response = saved()
    const submitted: QueryTab = {
      ...tab('draft', response.sql),
      name: response.name,
      view: queryViewSchema.parse({ view: 'chart', group: 'product' }),
      dirty: true,
    }
    expect(
      applySavedQueryToDraft(submitted, response, submitted),
    ).toMatchObject({
      id: 'saved-id',
      saved: { version: 2 },
      view: { group: 'product' },
      dirty: false,
    })
    const renamed = { ...submitted, name: 'New unsaved name' }
    expect(applySavedQueryToDraft(renamed, response, submitted)).toMatchObject({
      name: 'New unsaved name',
      dirty: true,
    })
  })
})
