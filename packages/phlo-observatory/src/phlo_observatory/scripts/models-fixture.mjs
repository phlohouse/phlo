/** One model that can be changed, tried, put live and undone, and what each step answers. */
const at = '2026-10-19T09:30:00Z'
// Tables that the other fixtures already know.
const model = 'orders_7'
const downstream = 'orders_8'
const path = `models/marts/${model}.sql`
const live = 'select id, note\nfrom raw.orders\nwhere note is not null\n'
const changeId = `${model}-1`

const workspaceModel = (name, dependencies = []) => ({
  asset_id: name,
  key: [name],
  model: name,
  target: `raw.${name}`,
  materialization: 'table',
  path: `models/marts/${name}.sql`,
  dependencies,
})

const job = (kind) => ({
  id: 'c'.repeat(32),
  kind,
  title: 'A change',
  details: { change: changeId },
  asked_by: 'sam',
  asked_at: at,
  state: 'done',
  started_at: at,
  finished_at: at,
  left_alone: false,
  going: null,
  said: null,
  result: null,
})

const table = (name, changed) => ({
  table: `raw.${name}`,
  same: false,
  rows_before: 200,
  rows_after: 180,
  added: 0,
  removed: 20,
  changed,
  key: ['id'],
  changed_columns: changed ? { note: changed } : {},
  columns_added: [],
  columns_removed: [],
  columns_retyped: {},
  note: null,
})

const aTry = () => ({
  name: `${model}-1`,
  status: 'success',
  created_at: at,
  expires_at: '2026-10-26T09:30:00Z',
  current: true,
  partition: null,
  error: null,
  assets: [model, downstream].map((key) => ({
    key,
    status: 'success',
    duration_seconds: 1.2,
    error: null,
    reason: null,
    failed_checks: [],
    fix: null,
  })),
  left_out: [],
  tables: [table(model, 0), table(downstream, 3)],
  warnings: [],
})

const step = () => ({
  by: 'sam',
  at,
  assets: [model, downstream],
  left_out: [],
  build: 'done',
  said: null,
  commit: null,
  steps: [
    { name: 'Wrote 1 file', seconds: 0.1, failed: false, said: '' },
    { name: 'Built 2 tables', seconds: 2.4, failed: false, said: '' },
  ],
  tables: [model, downstream].map((name) => ({
    name,
    seconds: 1.2,
    failed: false,
    said: '',
  })),
})

/** Answers about the project's models. Each fixture has its own change. */
export function modelAnswers() {
  let change = null

  const view = () => {
    const { sql, tried, live: isLive, undone, last } = change
    return {
      id: changeId,
      model,
      models: [
        {
          model,
          new: false,
          builds: true,
          added: 1,
          removed: 1,
          undone: Boolean(undone),
        },
      ],
      note: '',
      by: 'sam',
      mine: true,
      created_at: at,
      updated_at: at,
      state: undone ? 'undone' : isLive ? 'live' : 'draft',
      files: 1,
      new_model: false,
      builds: true,
      added: 1,
      removed: 1,
      tried: tried ? 'success' : null,
      live_at: isLive ? at : null,
      digest: 'd'.repeat(64),
      contents: [
        {
          path,
          model,
          before: live,
          content: sql,
          added: 1,
          removed: 1,
          moved: false,
        },
      ],
      left_out: [],
      asked: null,
      decision: null,
      comments: [],
      tries: tried ? [aTry()] : [],
      live: isLive ? step() : null,
      undone: undone ? step() : null,
      undone_models: {},
      job: last ? { ...job(last), lines: [] } : null,
      review_required: false,
      cannot_approve: null,
    }
  }

  const moves = {
    try: () => ({ tried: true }),
    live: () => ({ live: true }),
    undo: () => ({ undone: true }),
  }

  return (method, url, env, body) => {
    const about = url.pathname.replace('/api/v1', '')
    if (about === '/transform')
      return {
        env,
        status: 'available',
        engine: 'dbt',
        reason: null,
        workspace: '.',
        model_count: 2,
        test_count: 0,
        source_count: 1,
        models: [workspaceModel(model), workspaceModel(downstream, [[model]])],
      }
    const source = /^\/transform\/models\/([^/]+)\/source$/.exec(about)
    if (source)
      return {
        env,
        model: source[1],
        path,
        sql: change?.live && !change.undone ? change.sql : live,
        digest: 'e'.repeat(64),
        fixed_because: null,
      }
    if (about === '/changes' && method === 'POST') {
      change = { sql: JSON.parse(body).sql }
      return view()
    }
    if (about === '/changes') {
      const items = change ? [view()] : []
      return { items, total: items.length, review_required: false }
    }
    if (!change || !about.startsWith(`/changes/${changeId}`)) return undefined
    const move = about.slice(`/changes/${changeId}/`.length)
    if (!move) return view()
    if (move.endsWith('/rows'))
      return {
        table: url.searchParams.get('table'),
        added: [],
        removed: [{ id: 7, note: 'seventh order' }],
        changed: [],
        note: null,
      }
    if (method !== 'POST' || !Object.hasOwn(moves, move)) return undefined
    change = { ...change, ...moves[move](), last: `changes.${move}` }
    return job(change.last)
  }
}
