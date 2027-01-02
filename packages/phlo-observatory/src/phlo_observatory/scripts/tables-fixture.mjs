/** Answers about 402 tables, enough to find one, open it and see the map around it. */
const at = '2026-10-19T09:30:00Z'
const names = Array.from({ length: 402 }, (_, index) => `orders_${index}`)
const domains = ['Finance', 'Sales', 'Shop']

const listed = (name) => {
  const index = names.indexOf(name)
  return {
    asset_id: name,
    kind: 'table',
    relation: `raw.${name}`,
    domain: domains[index % domains.length],
    owner: null,
    description: 'Each order as it was placed.',
    layer: 'bronze',
    state: index < 26 && index !== 7 ? 'stopped' : 'up_to_date',
    updated_at: at,
    late_after_seconds: null,
    late_after_from: null,
    uses: 402 - index,
    column: null,
    loads: Array.from({ length: 6 }, (_, load) => ({
      run_id: `run-${load}`,
      state: index < 26 && load === 5 ? 'failed' : 'worked',
      at,
      rows: index < 26 && load === 5 ? null : 1200 + load * 40,
      rows_after: null,
      usual_rows: null,
      unusual: false,
      checks_passed: 3,
      checks_failed: 0,
    })),
  }
}

function tableList(url, env) {
  const q = url.searchParams.get('q') ?? ''
  const domain = url.searchParams.get('domain')
  const offset = Number(url.searchParams.get('offset') ?? 0)
  const limit = Number(url.searchParams.get('limit') ?? 25)
  const all = names.map(listed)
  const asked = all.filter((table) => table.asset_id.includes(q))
  const found = asked.filter((table) => !domain || table.domain === domain)
  const behind = (tables) =>
    tables.filter(({ state }) => state === 'stopped').length
  return {
    env,
    observed_at: at,
    total: all.length,
    attention: behind(all),
    never_loaded: 0,
    off: 0,
    files: 0,
    domains: domains.map((name) => {
      const tables = all.filter((table) => table.domain === name)
      return {
        domain: name,
        tables: tables.length,
        attention: behind(tables),
        matched: asked.filter((table) => table.domain === name).length,
      }
    }),
    layers: [{ layer: 'bronze', tables: all.length }],
    matched: found.length,
    offset,
    items: found.slice(offset, offset + limit),
    columns_searched: true,
    did_you_mean: null,
  }
}

const onMap = (name) => {
  const {
    relation: _relation,
    owner: _owner,
    late_after_seconds: _late,
    late_after_from: _from,
    column: _column,
    loads: _loads,
    ...rest
  } = listed(name)
  return { ...rest, inside: true }
}

const nothing = { tables: [], groups: [] }
const columns = [
  { name: 'id', type: 'bigint' },
  { name: 'note', type: 'varchar' },
]

const about = {
  '': (name) => ({
    ...assetOf(name),
    current_snapshot_id: '1',
    columns: columns.map((column) => ({ ...column, description: null })),
    schema_observed_at: at,
    materializations: [],
  }),
  '/preview': () => ({
    sql: 'select 1',
    columns,
    rows: [{ id: 1, note: 'first order' }],
    has_more: false,
  }),
  '/checks': () => ({
    history: { status: 'complete', unverifiable_checks: [] },
    definitions: [],
    executions: [],
  }),
}

const assetOf = (name) => ({
  id: name,
  key: [name],
  description: 'Each order as it was placed.',
  compute_kind: 'dlt',
  group_name: 'raw',
  domain: domains[names.indexOf(name) % domains.length],
  domain_said: false,
  is_source: false,
  dependencies: [],
  last_materialization_at: at,
  last_run_id: 'run-1',
  relation: `raw.${name}`,
  exported: null,
  history_scoped: true,
  load_modes: ['latest', 'backfill'],
  turned_off: false,
  row_count: 1,
})

/** The answer to a question about tables, or nothing when it is about something else. */
export function tableAnswer(url, env, ref) {
  const path = url.pathname.replace('/api/v1', '')
  const table = url.searchParams.get('table')
  if (path === '/tables') return tableList(url, env)
  if (path === '/table-lists') return { env, items: [] }
  if (path === '/tables/about')
    return {
      env,
      observed_at: at,
      table: listed(table),
      stopped_by: null,
      runs: [],
      next_at: null,
    }
  if (path === '/tables/map')
    return {
      env,
      observed_at: at,
      total: names.length,
      centre: onMap(table ?? names[0]),
      built_from: [],
      more_back: false,
      direct: { tables: [onMap('orders_8')], groups: [] },
      further: nothing,
      edges: [{ source: table ?? names[0], target: 'orders_8' }],
      depends: 1,
      files: 0,
      domains: ['Shop'],
      first_to_notice: null,
    }
  const access = /^\/tables\/(.+)\/access$/.exec(path)
  if (access)
    return {
      env,
      table_name: access[1],
      status: 'not_configured',
      message: null,
      policies: [],
      hidden_from_you: null,
      enforcers: [],
      unenforced_engines: [],
      allow_listed_readers: [],
      allow_listed_denied: [],
      labels: [],
      not_followed: null,
    }
  const asset = /^\/assets\/([^/]+)(\/.+)?$/.exec(path)
  const answer = asset && about[asset[2] ?? '']
  return answer ? { env, nessie_ref: ref, ...answer(asset[1]) } : undefined
}
