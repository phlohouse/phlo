/** Reads what the lakehouse has been doing: runs by outcome, domain and cause, and their logs. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import {
  environmentSchema,
  optionalRead,
  orNotFound,
  phloApi,
  query,
} from './client'
import { maintenanceSchema } from './pipelines'

const count = z.number().int().nonnegative()
const seconds = z.number().nonnegative()

export const runStateSchema = z.enum([
  'worked',
  'failed',
  'running',
  'waiting',
  'cancelled',
])
const reasonKindSchema = z.enum([
  'unreachable',
  'refused',
  'stopped',
  'table',
  'column',
  'new_column',
  'file',
  'check',
  'row',
  'code',
  'error',
])
const stoppedStateSchema = z.enum([
  'failed',
  'held',
  'retrying',
  // It failed again since, for another reason.
  'replaced',
  'recovered',
])
const bucketsSchema = z.array(z.object({ runs: count, failed: count }))
/** `files` says how many of them are exported files, and not tables. */
const domainCountSchema = z.object({
  domain: z.string(),
  count,
  files: count,
  /** A few of them. */
  names: z.array(z.string()),
})
export const failureReasonSchema = z.object({
  id: z.string(),
  kind: reasonKindSchema,
  title: z.string(),
  detail: z.string(),
  subject: z.string().nullable(),
  error_type: z.string().nullable(),
  file: z.string().nullable(),
  line: z.number().int().nullable(),
  stage: z.string().nullable(),
  first_failed_at: z.string(),
  last_failed_at: z.string(),
  latest_run_id: z.string(),
  run_count: count,
  stopped_count: count,
  recovered_count: count,
  /** Those that failed again since, for another reason. */
  replaced_count: count,
  /** Those that the project no longer has, which nothing waits for. */
  gone_count: count,
  retrying_count: count,
  never_loaded_count: count,
  /** Its failures over the time looked at, in the same steps as all runs. */
  buckets: bucketsSchema,
  domains: z.array(domainCountSchema),
  affected: z.array(z.string()),
  /** Days, or other partitions, that are still missing: a few, and how many. */
  missing: z.array(z.string()),
  missing_count: count,
  /** Failed jobs that build no table, or stopped before saying which. */
  jobs: z.array(
    z.object({
      job_id: z.string(),
      state: stoppedStateSchema,
      run_id: z.string(),
    }),
  ),
})
const backfillProgressSchema = z.object({
  id: z.string(),
  /** Its days, or other partitions, in order. */
  first: z.string().nullable(),
  last: z.string().nullable(),
  total: z.number().int().positive(),
  worked: count,
  failed: count,
  running: count,
  waiting: count,
  cancelled: count,
  /** The day that it is on. */
  current: z.string().nullable(),
  left_seconds: seconds.nullable(),
})
export const activitySchema = z.object({
  env: environmentSchema,
  observed_at: z.string(),
  since: z.string(),
  buckets_since: z.string(),
  bucket_seconds: z.number().int().positive(),
  complete: z.boolean(),
  runs: z.object({
    worked: count,
    failed: count,
    running: count,
    waiting: count,
    cancelled: count,
  }),
  buckets: bucketsSchema,
  tables: z.object({
    total: count,
    stopped: count,
    late: count,
    never_loaded: count,
    off: count,
    without_owner: count,
    without_description: count,
    domains: z.array(
      z.object({
        domain: z.string(),
        tables: count,
        stopped: count,
        late: count,
        never_loaded: count,
        off: count,
      }),
    ),
  }),
  reasons: z.array(failureReasonSchema),
  domains: z.array(
    z.object({
      domain: z.string(),
      runs: count,
      buckets: bucketsSchema,
    }),
  ),
  running: z.array(
    z.object({
      run_id: z.string(),
      tables: z.array(z.string()),
      table_count: count,
      file_count: count,
      domains: z.array(z.string()),
      started_at: z.string(),
      doing: z.string().nullable(),
      /** Set when it is a whole load of many days. */
      backfill: backfillProgressSchema.nullable(),
      elapsed_seconds: seconds,
      usual_seconds: seconds.nullable(),
      slow: z.boolean(),
    }),
  ),
})
const reasonDetailSchema = failureReasonSchema.extend({
  env: environmentSchema,
  buckets_since: z.string(),
  bucket_seconds: z.number().int().positive(),
  next_at: z.string().nullable(),
  tables: z.array(
    z.object({
      asset_id: z.string(),
      kind: z.enum(['table', 'file']),
      domain: z.string(),
      state: stoppedStateSchema,
      run_id: z.string(),
      failed_at: z.string(),
      last_worked_at: z.string().nullable(),
      missing: z.array(z.object({ partition: z.string(), run_id: z.string() })),
      layer: z.enum(['bronze', 'silver', 'gold']).nullable(),
      description: z.string().nullable(),
      uses: count,
    }),
  ),
  retry_run_ids: z.array(z.string()),
  downstream_count: count,
  downstream_files: count,
})
export const activityRunSchema = z.object({
  run_id: z.string(),
  job_id: z.string(),
  state: runStateSchema,
  created_at: z.string(),
  started_at: z.string().nullable(),
  ended_at: z.string().nullable(),
  duration_seconds: seconds.nullable(),
  tables: z.array(z.string()),
  table_count: count,
  /** Those of them that are exported files. */
  file_count: count,
  domains: z.array(z.string()),
  partition: z.string().nullable(),
  reason_id: z.string().nullable(),
  reason: z.string().nullable(),
  /** Set when it is a whole load of many days. The run is then the one it is on. */
  backfill: backfillProgressSchema.nullable(),
})
const backfillSchema = z.object({
  env: environmentSchema,
  observed_at: z.string(),
  run: activityRunSchema,
  progress: backfillProgressSchema,
  /** Someone stopped it, and what was running then is not over yet. */
  stopping: z.boolean(),
  launched_by: z.string().nullable(),
  parts: z.array(
    z.object({
      partition: z.string(),
      state: runStateSchema,
      run_id: z.string().nullable(),
      reason: z.string().nullable(),
    }),
  ),
  /** The tables that it builds once and not for each day. */
  rest: z.array(
    z.object({
      asset_id: z.string(),
      state: runStateSchema,
      run_id: z.string(),
    }),
  ),
  reasons: z.array(z.object({ id: z.string(), title: z.string(), count })),
  retry_run_ids: z.array(z.string()),
  /** Days that a command has yet to start, which only stops with the command. */
  goes_on_regardless: z.boolean(),
})
const runPageSchema = z.object({
  env: environmentSchema,
  total: count,
  items: z.array(activityRunSchema),
  next_cursor: z.string().nullable(),
})
const upcomingSchema = z.object({
  env: environmentSchema,
  until: z.string(),
  count,
  turns: z.array(
    z.object({ at: z.string(), count, names: z.array(z.string()) }),
  ),
  paused: count,
})
const levelSchema = z.enum(['debug', 'info', 'warning', 'error'])
const storySchema = z.object({
  env: environmentSchema,
  run: activityRunSchema,
  /** The load of many days that it is one run of. */
  part_of: z
    .object({
      backfill_id: z.string(),
      total: count.nullable(),
      /** It cannot be cancelled by itself. */
      ends_together: z.boolean(),
    })
    .nullable(),
  status: z.string(),
  launched_by: z.string().nullable(),
  tags: z.record(z.string(), z.string()),
  tables: z.array(
    z.object({
      asset_id: z.string(),
      /** False when it was deleted since, or got another name. */
      in_project: z.boolean(),
      kind: z.enum(['table', 'file']),
      domain: z.string(),
      state: z.enum([
        'worked',
        'failed',
        'held',
        'running',
        'waiting',
        'cancelled',
      ]),
      duration_seconds: seconds.nullable(),
      attempts: count,
      stages: z.array(
        z.object({
          name: z.string(),
          state: z.enum(['worked', 'failed', 'running', 'not_run']),
          duration_seconds: seconds.nullable(),
        }),
      ),
      reason: z.string().nullable(),
      finished_at: z.string().nullable(),
      /** How many it wrote, where the load said so. */
      rows: count.nullable(),
      checks_passed: count,
      checks_failed: count,
    }),
  ),
  reason: failureReasonSchema
    .pick({
      id: true,
      kind: true,
      title: true,
      detail: true,
      subject: true,
      error_type: true,
      file: true,
      line: true,
      stage: true,
    })
    .extend({ attempts: count })
    .nullable(),
  probably: z.array(z.string()),
  effect: z.array(z.string()),
  failing_since: z.string().nullable(),
  last_worked_at: z.string().nullable(),
  usual_seconds: seconds.nullable(),
  recorded: z.boolean(),
})
const linesSchema = z.object({
  env: environmentSchema,
  run_id: z.string(),
  finished: z.boolean(),
  total: count,
  errors: count,
  warnings: count,
  matching: count,
  first_error: count.nullable(),
  /** How many of the matching lines come before and after these. */
  earlier: count,
  later: count,
  items: z.array(
    z.object({
      number: count,
      at: z.string(),
      level: levelSchema,
      source: z.string(),
      stage: z.string().nullable(),
      text: z.string(),
      detail: z.string().nullable(),
    }),
  ),
})
const logsSchema = z.object({
  env: environmentSchema,
  observed_at: z.string(),
  since: z.string(),
  bucket_seconds: count,
  buckets: z.array(z.object({ lines: count, errors: count, warnings: count })),
  lines: count,
  unusual: z.array(
    z.object({
      at: z.string(),
      kind: z.string(),
      subject: z.string(),
      text: z.string(),
      count,
      run_id: z.string().nullable(),
      dated: z.boolean(),
      reason_id: z.string().nullable(),
      // What a failure stopped: a few of the tables, and how many there are.
      tables: z.array(z.string()),
      table_count: count,
      file_count: count,
      domains: z.array(z.string()),
    }),
  ),
  entries: z.array(
    z.object({
      at: z.string(),
      first_at: z.string(),
      level: levelSchema,
      origin: z.enum(['run', 'service']),
      source: z.string(),
      source_count: count,
      text: z.string(),
      count,
      run_id: z.string().nullable(),
      domains: z.array(z.string()),
      /** Its line says when it was written. Otherwise the time is a guess. */
      dated: z.boolean(),
    }),
  ),
  entry_count: count,
  services: z.array(z.string()),
  domains: z.array(z.string()),
  learning: z.array(z.string()),
  /** The newest lines of a service whose lines carry no times. */
  file_lines: z.array(z.string()),
})

export type Activity = z.infer<typeof activitySchema>
export type FailureReason = z.infer<typeof failureReasonSchema>
export type ReasonDetail = Awaited<ReturnType<typeof getReason>>
export type ActivityRun = z.infer<typeof activityRunSchema>
export type BackfillProgress = z.infer<typeof backfillProgressSchema>
export type Backfill = z.infer<typeof backfillSchema>
export type RunState = z.infer<typeof runStateSchema>
export type RunStory = z.infer<typeof storySchema>
export type RunLines = z.infer<typeof linesSchema>
export type RunLine = RunLines['items'][number]
export type ActivityLogs = z.infer<typeof logsSchema>
export type Upcoming = z.infer<typeof upcomingSchema>

/** The stretches of time the runs pages look back over. */
export const rangeSchema = z.enum(['24h', '7d', '30d'])
export type ActivityRange = z.infer<typeof rangeSchema>
export const rangeHours: Record<ActivityRange, number> = {
  '24h': 24,
  '7d': 168,
  '30d': 720,
}

export const readActivity = (env: string, range: ActivityRange) =>
  phloApi(
    `api/v1/run-activity?${query({ env, hours: rangeHours[range] })}`,
    activitySchema,
    { env, timeoutMs: 30_000 },
  )

const runsFilter = z.object({
  env: environmentSchema,
  range: rangeSchema,
  state: runStateSchema.optional(),
  domain: z.string().optional(),
  reason: z.string().optional(),
  q: z.string().optional(),
  /** The exact name of a table or a job. */
  subject: z.string().optional(),
  start: z.string().optional(),
  end: z.string().optional(),
  cursor: z.string().optional(),
})
type RunsFilter = z.infer<typeof runsFilter>

const readRuns = ({ range, ...filter }: RunsFilter) =>
  phloApi(
    `api/v1/run-activity/runs?${query({ ...filter, hours: rangeHours[range] })}`,
    runPageSchema,
    { env: filter.env, timeoutMs: 30_000 },
  )

export const getActivityRuns = createServerFn({ method: 'GET' })
  .validator(runsFilter)
  .handler(({ data }) => readRuns(data))

export const getRunsPage = createServerFn({ method: 'GET' })
  .validator(runsFilter)
  .handler(async ({ data }) => {
    const [activity, runs] = await Promise.all([
      readActivity(data.env, data.range),
      readRuns(data),
    ])
    return { activity, runs }
  })

/** What the schedules start next, or null when they cannot be read. */
export const getUpcoming = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(async ({ data: { env } }) => {
    const upcoming = await optionalRead(
      phloApi(
        `api/v1/run-activity/upcoming?${query({ env })}`,
        upcomingSchema,
        { env },
      ),
    )
    return upcoming.state === 'available' ? upcoming.data : null
  })

export const getReason = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      env: environmentSchema,
      id: z.string().min(1),
      range: rangeSchema,
    }),
  )
  .handler(async ({ data: { env, id, range } }) => ({
    ...(await phloApi(
      `api/v1/run-activity/reasons/${encodeURIComponent(id)}?${query({ env, hours: rangeHours[range] })}`,
      reasonDetailSchema,
      { env, timeoutMs: 30_000 },
    )),
    observed_at: new Date().toISOString(),
  }))

const linesRequest = z.object({
  env: environmentSchema,
  run: z.string().min(1),
  level: z.enum(['problems', 'info', 'debug']),
  q: z.string().max(512).optional(),
  /** Whose first error to point at. */
  table: z.string().max(1024).optional(),
  after: count.optional(),
  before: count.optional(),
  limit: z.number().int().positive().max(2000),
})

const readLines = ({ run, ...rest }: z.infer<typeof linesRequest>) =>
  phloApi(
    `api/v1/runs/${encodeURIComponent(run)}/lines?${query(rest)}`,
    linesSchema,
    { env: rest.env },
  )

export const getRunLines = createServerFn({ method: 'GET' })
  .validator(linesRequest)
  .handler(({ data }) => readLines(data))

export const getRunPage = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, id: z.string().min(1) }))
  .handler(async ({ data: { env, id } }) => {
    const [story, maintenance] = await Promise.all([
      orNotFound(
        phloApi(
          `api/v1/runs/${encodeURIComponent(id)}/story?${query({ env })}`,
          storySchema,
          { env, timeoutMs: 30_000 },
        ),
      ),
      optionalRead(
        phloApi(
          `api/v1/maintenance-windows?${query({ env })}`,
          maintenanceSchema,
          { env },
        ),
      ),
    ])
    return {
      env,
      story,
      maintenance:
        maintenance.state === 'available' ? maintenance.data.items : [],
      observed_at: new Date().toISOString(),
    }
  })

export const getBackfill = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, id: z.string().min(1) }))
  .handler(({ data: { env, id } }) =>
    orNotFound(
      phloApi(
        `api/v1/run-activity/backfills/${encodeURIComponent(id)}?${query({ env })}`,
        backfillSchema,
        { env, timeoutMs: 30_000 },
      ),
    ),
  )

/** Stops as many of its runs as fit in one request, and says how many are left. */
export const cancelBackfill = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      backfill_id: z.string().min(1),
      idempotency_key: z.string().uuid(),
      confirmed: z.literal(true),
    }),
  )
  .handler(({ data: { env, backfill_id, ...body } }) =>
    phloApi(
      `api/v1/run-activity/backfills/${encodeURIComponent(backfill_id)}/cancel?${query({ env })}`,
      z.object({
        env: environmentSchema,
        backfill_id: z.string(),
        stopped: count,
        left: count,
        problem: z.string().nullable(),
      }),
      { env, body, timeoutMs: 120_000 },
    ),
  )

export const getActivityLogs = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      env: environmentSchema,
      hours: z.number().int().min(1).max(72),
      q: z.string().max(512).optional(),
      domain: z.string().optional(),
      service: z.string().optional(),
      level: z.enum(['problems', 'info']).optional(),
      limit: z.number().int().positive().max(1000).optional(),
    }),
  )
  .handler(({ data }) =>
    phloApi(`api/v1/run-activity/logs?${query(data)}`, logsSchema, {
      env: data.env,
      timeoutMs: 30_000,
    }),
  )

const standingTablesSchema = z.object({
  env: environmentSchema,
  total: count,
  items: z.array(
    z.object({
      asset_id: z.string(),
      domain: z.string(),
      state: z.enum(['off', 'stopped', 'late', 'never_loaded', 'up_to_date']),
      owner: z.string().nullable(),
    }),
  ),
})

export const getStandingTables = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      env: environmentSchema,
      state: z.enum(['stopped', 'late', 'never_loaded']).optional(),
      owned: z.boolean().optional(),
      described: z.boolean().optional(),
      domains: z.array(z.string()).max(100).optional(),
    }),
  )
  .handler(({ data: { env, state, owned, described, domains = [] } }) => {
    const params = new URLSearchParams({ env, limit: '5000' })
    if (state) params.set('state', state)
    if (owned !== undefined) params.set('owned', String(owned))
    if (described !== undefined) params.set('described', String(described))
    for (const domain of domains) params.append('domain', domain)
    return phloApi(
      `api/v1/run-activity/tables?${params.toString()}`,
      standingTablesSchema,
      { env, timeoutMs: 30_000 },
    )
  })

/** How many runs one request starts again. More are asked for in turns, so progress shows. */
export const retriedTogether = 20

export const retryReason = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      reason_id: z.string().min(1),
      run_ids: z.array(z.string().min(1)).min(1).max(retriedTogether),
      idempotency_key: z.string().uuid(),
      confirmed: z.literal(true),
    }),
  )
  .handler(({ data: { env, reason_id, ...body } }) =>
    phloApi(
      `api/v1/run-activity/reasons/${encodeURIComponent(reason_id)}/retry?${query({ env })}`,
      z.object({
        env: environmentSchema,
        reason_id: z.string(),
        items: z.array(
          z.object({
            run_id: z.string(),
            new_run_id: z.string().nullable(),
            problem: z.string().nullable(),
          }),
        ),
      }),
      { env, body, timeoutMs: 120_000 },
    ),
  )
