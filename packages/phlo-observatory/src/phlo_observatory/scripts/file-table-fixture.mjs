/** Answers for the way from a CSV file to a table, enough to click through it once. */
const at = '2026-10-19T09:30:00Z'
export const uploadId = 'a'.repeat(32)
// The table it becomes is one that the other fixtures already know.
const assetId = 'orders_7'
const raw = {
  order_id: '1',
  customer: 'cust17',
  country: 'GB',
  amount: '12.40',
  day: '03/12/2026',
}
const columns = [
  { name: 'order_id', type: 'integer' },
  { name: 'customer', type: 'string' },
  { name: 'country', type: 'string' },
  { name: 'amount', type: 'number' },
  { name: 'day', type: 'date' },
]

const upload = (env) => ({
  upload_id: uploadId,
  env,
  filename: 'orders.csv',
  checksum: 'b'.repeat(64),
  byte_count: 6000,
  actor: 'sam',
  created_at: at,
  version: 1,
  status: 'retained',
  columns: columns.map(({ name, type }) => ({
    column: name,
    name,
    type,
    nullable: false,
    date_format: 'day_first',
    qualifiers: null,
  })),
  row_count: 200,
  parse_errors: [],
  error_count: 0,
  errors: [],
  reviewed_by: null,
  reviewed_at: null,
  raw_columns: columns.map(({ name }) => name),
  raw_rows: [raw],
  rows: [],
  sample_limit: 25,
  loaded: false,
  questions: [
    {
      kind: 'date_order',
      column: 'day',
      example: raw.day,
      day_first: '2026-12-03',
      month_first: '2026-03-12',
      likely: null,
    },
  ],
})

const noCountry = { column: 'country', rule: 'required', value: null }
const fileTable = (env, broken) => ({
  env,
  table: 'orders',
  asset_id: assetId,
  folder: 'inbox/orders',
  owner: 'sam',
  schedule: null,
  expect_within_hours: null,
  files_late: false,
  columns: columns.map(({ name, type }) => ({
    name,
    source: name,
    type,
    dates: type === 'date' ? 'day_first' : null,
    different: 4,
    lowest: null,
    highest: null,
  })),
  left_out: [],
  files: [
    {
      name: 'orders.csv',
      rows: 200,
      byte_count: 6000,
      modified_at: at,
      new_columns: [],
    },
  ],
  row_count: 200,
  problem_count: broken ? 1 : 0,
  bad_row_count: broken ? 1 : 0,
  problems: broken
    ? [
        {
          file: 'orders.csv',
          row: 15,
          column: 'country',
          rule: 'required',
          message: 'country is empty.',
          values: { ...raw, country: '' },
        },
      ]
    : [],
  set_aside_count: 0,
  checks: broken ? [noCountry] : [],
  suggested: [{ ...noCountry, worth_it: true, seen: 200 }],
  written: [
    'domains/files/ingest/orders.yml',
    'domains/files/ingest/orders.py',
  ],
  description: 'table: orders\n',
  is_sample: true,
  can_practise: !broken,
})

const story = (env) => ({
  env,
  run: {
    run_id: 'run-file',
    job_id: '__ASSET_JOB',
    state: 'worked',
    created_at: at,
    started_at: at,
    ended_at: at,
    duration_seconds: 4,
    tables: [assetId],
    table_count: 1,
    file_count: 0,
    domains: ['Sales'],
    partition: null,
    reason_id: null,
    reason: null,
    backfill: null,
  },
  part_of: null,
  status: 'SUCCESS',
  launched_by: 'sam',
  tags: {},
  tables: [],
  reason: null,
  probably: [],
  effect: [],
  failing_since: null,
  last_worked_at: at,
  usual_seconds: null,
  recorded: true,
})

/** Keeps whether someone broke the table to practise. */
export function fileTableAnswers() {
  let broken = false
  return (method, url, env) => {
    const path = url.pathname.replace('/api/v1', '')
    if (path === '/uploads/samples/orders') return upload(env)
    if (path === `/uploads/csv/${uploadId}`) return upload(env)
    if (path === '/runs/run-file/story') return story(env)
    if (path === '/file-tables/orders/load')
      return { state: 'started', run_id: 'run-file' }
    if (path === '/file-tables/orders/practice') broken = true
    if (path === '/file-tables' && method === 'GET')
      return { env, items: [{ table: 'orders', asset_id: assetId }] }
    return path.startsWith('/file-tables') ? fileTable(env, broken) : undefined
  }
}
