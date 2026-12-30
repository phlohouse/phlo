/** A problem as the API tells of it, for tests. */
import type { Problem, ProblemDetail } from '@/lib/data/api/problems'

export const problem = (more: Partial<Problem> = {}): Problem => ({
  id: 'p-1',
  kind: 'report',
  title: 'Refunds look doubled',
  says: 'Since Monday.',
  reason_id: null,
  check: null,
  failed_rows: null,
  all_rows: null,
  times: null,
  due_at: null,
  updated_at: null,
  tables: ['daily_sales'],
  table_count: 1,
  domains: ['Sales'],
  run_id: null,
  began_at: '2026-12-22T08:00:00Z',
  reporter: { id: 'priya', name: 'Priya Shah', you: false },
  taker: null,
  taken_at: null,
  ended_at: null,
  ended_by: null,
  solved: null,
  issue: null,
  notes: 0,
  paused: 0,
  watching: false,
  ...more,
})

export const problemDetail = (
  more: Partial<ProblemDetail> = {},
): ProblemDetail => ({
  ...problem(),
  env: 'prod',
  all_tables: ['daily_sales'],
  owner: null,
  all_notes: [],
  paused_schedules: [],
  earlier: [],
  signature_needed: false,
  version: '1',
  check_sql: null,
  finding: null,
  ...more,
})
