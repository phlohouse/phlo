/** Activity for tests: three teams, with a source that is down and a column that is missing. */
import type { Activity, FailureReason } from './data/api/activity'

export const reason = (change: Partial<FailureReason> = {}): FailureReason => ({
  id: 'shop-db',
  kind: 'unreachable',
  title: 'shop-db did not answer',
  detail: 'ConnectionError: shop-db:5432',
  subject: 'shop-db',
  error_type: 'ConnectionError',
  file: null,
  line: null,
  stage: 'extract',
  first_failed_at: '2026-12-22T20:10:00Z',
  last_failed_at: '2026-12-22T20:12:00Z',
  latest_run_id: 'run-38',
  run_count: 38,
  stopped_count: 38,
  recovered_count: 0,
  gone_count: 0,
  retrying_count: 0,
  never_loaded_count: 0,
  buckets: Array.from({ length: 24 }, (_, hour) => ({
    runs: hour === 23 ? 38 : 0,
    failed: hour === 23 ? 38 : 0,
  })),
  teams: [
    { team: 'shop', count: 30, files: 0 },
    { team: 'finance', count: 8, files: 0 },
  ],
  affected: ['raw/orders', 'raw/refunds'],
  jobs: [],
  ...change,
})

export const activity = (change: Partial<Activity> = {}): Activity => ({
  env: 'sandbox',
  observed_at: '2026-12-22T20:30:00Z',
  since: '2026-12-21T20:30:00Z',
  buckets_since: '2026-12-21T21:00:00Z',
  bucket_seconds: 3600,
  complete: true,
  runs: { worked: 200, failed: 44, running: 0, waiting: 0, cancelled: 0 },
  buckets: Array.from({ length: 24 }, (_, hour) => ({
    runs: 10,
    failed: hour === 23 ? 44 : 0,
  })),
  tables: {
    total: 640,
    stopped: 44,
    late: 6,
    never_loaded: 10,
    without_owner: 0,
    without_description: 0,
    teams: [
      { team: 'shop', tables: 300, stopped: 30, late: 6, never_loaded: 0 },
      { team: 'finance', tables: 200, stopped: 8, late: 0, never_loaded: 10 },
      { team: 'marketing', tables: 140, stopped: 6, late: 0, never_loaded: 0 },
    ],
  },
  reasons: [
    reason(),
    reason({
      id: 'clicks',
      kind: 'column',
      title: 'The column clicks is missing',
      subject: 'clicks',
      run_count: 6,
      stopped_count: 6,
      teams: [{ team: 'marketing', count: 6, files: 0 }],
      affected: ['raw/ads'],
    }),
    reason({
      id: 'fixed',
      title: 'Fixed since',
      stopped_count: 0,
      recovered_count: 3,
    }),
  ],
  teams: [],
  running: [],
  ...change,
})
