/** Example answers about tables, for tests. */
import type {
  ListedTable,
  MapTable,
  TableAbout,
  TableMap,
  TablePage,
} from './data/api/tables'
import type { ApiAssetDetail, Exported } from './data/api/assets'

export const now = '2026-12-22T12:00:00Z'

export const listed = (more: Partial<ListedTable> = {}): ListedTable => ({
  asset_id: 'dlt_sales_orders',
  kind: 'table',
  relation: 'raw.sales_orders',
  domain: 'Sales',
  owner: 'Sales',
  description: 'Each order as it was placed.',
  layer: 'bronze',
  state: 'up_to_date',
  updated_at: '2026-12-22T09:30:00Z',
  late_after_seconds: null,
  late_after_from: null,
  uses: 14,
  column: null,
  loads: [],
  ...more,
})

export const page = (more: Partial<TablePage> = {}): TablePage => ({
  env: 'prod',
  observed_at: now,
  total: 402,
  attention: 26,
  never_loaded: 200,
  off: 0,
  files: 0,
  domains: [
    { domain: 'Finance', tables: 60, attention: 26, matched: 60 },
    { domain: 'Sales', tables: 342, attention: 0, matched: 342 },
  ],
  layers: [{ layer: 'gold', tables: 96 }],
  matched: 402,
  offset: 0,
  items: [
    listed({
      asset_id: 'dlt_finance_orders',
      domain: 'Finance',
      state: 'stopped',
    }),
    listed(),
  ],
  columns_searched: true,
  did_you_mean: null,
  ...more,
})

export const about = (more: Partial<TableAbout> = {}): TableAbout => ({
  env: 'prod',
  observed_at: now,
  table: listed(),
  stopped_by: null,
  runs: [],
  next_at: null,
  ...more,
})

export const onMap = (more: Partial<MapTable> = {}): MapTable => ({
  asset_id: 'orders',
  kind: 'table',
  inside: true,
  domain: 'Sales',
  description: null,
  layer: 'silver',
  state: 'up_to_date',
  updated_at: '2026-12-22T09:30:00Z',
  uses: 3,
  ...more,
})

const nothing = { tables: [], groups: [] }
export const tableMap = (more: Partial<TableMap> = {}): TableMap => ({
  env: 'prod',
  observed_at: now,
  total: 402,
  centre: onMap(),
  built_from: [],
  more_back: false,
  direct: nothing,
  further: nothing,
  edges: [],
  depends: 0,
  files: 0,
  domains: [],
  first_to_notice: null,
  ...more,
})

/** What a file that goes to one folder says about itself. */
export const exported = (more: Partial<Exported> = {}): Exported => ({
  state: 'delivered',
  files: [{ name: 'daily_sales', path: 'daily_sales.csv', size_bytes: 412 }],
  made_from: [{ relation: 'gold.daily_sales', asset_id: 'gold.daily_sales' }],
  goes_to: [
    {
      name: 'finance_folder',
      kind: 'folder',
      location: 'file:///srv/finance/daily_sales_file',
      error: null,
    },
  ],
  kept_in: 'exports/daily_sales_file',
  ...more,
})

export const detail = (more: Partial<ApiAssetDetail> = {}): ApiAssetDetail => ({
  id: 'dlt_sales_orders',
  key: ['dlt_sales_orders'],
  description: 'Each order as it was placed.',
  compute_kind: 'dlt',
  group_name: 'sales',
  domain: 'Sales',
  domain_said: false,
  is_source: false,
  turned_off: false,
  dependencies: [],
  last_materialization_at: '2026-12-22T09:30:00Z',
  last_run_id: 'run-1',
  relation: 'raw.sales_orders',
  exported: null,
  history_scoped: true,
  load_modes: ['latest', 'backfill'],
  layer: 'bronze',
  row_count: 40,
  current_snapshot_id: '2',
  columns: [
    { name: 'id', type: 'long', description: null },
    { name: 'name', type: 'string', description: null },
    { name: 'amount', type: 'double', description: null },
    { name: '_phlo_run_id', type: 'string', description: null },
  ],
  schema_observed_at: now,
  materializations: [],
  ...more,
})
