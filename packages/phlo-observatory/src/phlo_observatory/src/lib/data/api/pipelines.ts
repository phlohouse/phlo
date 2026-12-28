/** Validates and executes pipeline listing, scheduling, and run operations. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { savedWordsSchema } from './assistant'
import { environmentSchema, orNotFound, phloApi } from './client'

export const runStatusSchema = z.enum([
  'NOT_STARTED',
  'MANAGED',
  'QUEUED',
  'STARTING',
  'STARTED',
  'SUCCESS',
  'FAILURE',
  'CANCELING',
  'CANCELED',
])
const jobSchema = z.object({
  id: z.string(),
  /** What people call it: the project's own words, or what it builds and when. */
  name: z.string(),
  /** Whether the name and the description are the project's own words. */
  named: z.boolean(),
  described: z.boolean(),
  repository_name: z.string(),
  description: z.string().nullable(),
  domain: z.string().nullable(),
  owners: z.array(z.string()),
  source: z.string().nullable(),
  feeds_batch_release: z.boolean(),
  selected_assets: z.array(z.array(z.string())),
  /** Those of them that are turned off, by their id. */
  turned_off: z.array(z.string()),
})
export const runSchema = z.object({
  run_id: z.string(),
  job_id: z.string(),
  status: runStatusSchema,
  created_at: z.string(),
  started_at: z.string().nullable(),
  ended_at: z.string().nullable(),
  duration_seconds: z.number().nonnegative().nullable(),
  selected_assets: z.array(z.array(z.string())),
  tags: z.record(z.string(), z.string()).optional(),
})
export const jobsSchema = z.object({
  env: environmentSchema,
  items: z.array(jobSchema),
  next_cursor: z.string().nullable(),
})
const runsSchema = z.object({
  env: environmentSchema,
  items: z.array(runSchema),
  next_cursor: z.string().nullable(),
})
type RunError = {
  message: string
  class_name: string | null
  stack: Array<string>
  causes: Array<RunError>
}
const runErrorSchema: z.ZodType<RunError> = z.lazy(() =>
  z.object({
    message: z.string(),
    class_name: z.string().nullable(),
    stack: z.array(z.string()),
    causes: z.array(runErrorSchema),
  }),
)
const capturedLogsSchema = z.object({
  file_key: z.string(),
  step_keys: z.array(z.string()),
  stdout: z.string().nullable(),
  stderr: z.string().nullable(),
  available: z.boolean(),
  truncated: z.boolean(),
})
const eventsSchema = z.object({
  env: environmentSchema,
  run_id: z.string(),
  truncated: z.boolean(),
  next_cursor: z.string().nullable(),
  items: z.array(
    z.object({
      event_type: z.string(),
      message: z.string(),
      timestamp: z.string(),
      step_key: z.string().nullable(),
      level: z.string().nullable(),
      error: runErrorSchema.nullable(),
      captured_file_key: z.string().nullable(),
      captured_step_keys: z.array(z.string()),
    }),
  ),
  captured_logs: z.array(capturedLogsSchema).optional(),
  captured_logs_available: z.boolean().optional(),
})
const schedulesSchema = z.object({
  env: environmentSchema,
  items: z.array(
    z.object({
      id: z.string(),
      job_id: z.string(),
      status: z.enum(['RUNNING', 'STOPPED']).or(z.string()),
      kind: z.enum(['schedule', 'automation']),
      cron: z.string().nullable(),
      timezone: z.string().nullable(),
      assets: z.array(
        z.object({
          asset_id: z.string(),
          cron: z.string().nullable(),
          timezone: z.string().nullable(),
          condition: z.string().nullable(),
        }),
      ),
      other_assets: z.array(z.string()),
    }),
  ),
})
export type JobSchedule = z.infer<typeof schedulesSchema>['items'][number]
const jobRequest = z.object({
  env: environmentSchema,
  id: z.string().min(1),
})
const runLogRequest = z.object({
  env: environmentSchema,
  id: z.string().min(1),
  run: z.string().min(1),
  cursor: z.string().min(1).optional(),
})

export type ApiRun = z.infer<typeof runSchema>

export const maintenanceSchema = z.object({
  env: environmentSchema,
  status: z.enum(['configured', 'unavailable']),
  items: z.array(
    z.object({
      id: z.string(),
      starts_at: z.string(),
      ends_at: z.string(),
      description: z.string().nullable(),
    }),
  ),
})

export async function collectRunPages(
  read: (cursor: string | null) => Promise<z.infer<typeof runsSchema>>,
) {
  const items: Array<ApiRun> = []
  const seen = new Set<string>()
  let cursor: string | null = null
  do {
    const page = await read(cursor)
    items.push(...page.items)
    cursor = page.next_cursor
    if (cursor && seen.has(cursor))
      throw new Error('Run history cursor did not advance.')
    if (cursor) seen.add(cursor)
  } while (cursor)
  return items
}

function readRuns(env: z.infer<typeof environmentSchema>, jobId?: string) {
  const base = `api/v1/runs?env=${env}&limit=100${jobId ? `&job_id=${encodeURIComponent(jobId)}` : ''}`
  return collectRunPages((cursor) =>
    phloApi(
      `${base}${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`,
      runsSchema,
      { env },
    ),
  )
}

export const getPipelineList = createServerFn({ method: 'GET' })
  .validator(environmentSchema)
  .handler(async ({ data: env }) => {
    const [jobs, runs, maintenance] = await Promise.all([
      phloApi(`api/v1/jobs?env=${env}`, jobsSchema, { env }),
      readRuns(env),
      phloApi(`api/v1/maintenance-windows?env=${env}`, maintenanceSchema, {
        env,
      }),
    ])
    return {
      jobs: jobs.items,
      runs,
      maintenance,
      env,
      observed_at: new Date().toISOString(),
    }
  })

/** What each job is called, by its id. */
export const getJobNames = createServerFn({ method: 'GET' })
  .validator(environmentSchema)
  .handler(async ({ data: env }) => {
    const jobs = await phloApi(`api/v1/jobs?env=${env}`, jobsSchema, { env })
    return Object.fromEntries(jobs.items.map(({ id, name }) => [id, name]))
  })

/** Names a job, or says what it does. An empty text takes the old one away. */
export const saveJobWords = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      job_id: z.string().min(1),
      name: z.string().max(120).optional(),
      description: z.string().max(2000).optional(),
    }),
  )
  .handler(({ data: { env, job_id: id, ...body } }) =>
    phloApi(
      `api/v1/jobs/${encodeURIComponent(id)}/description?env=${env}`,
      savedWordsSchema,
      { env, body, timeoutMs: 120_000 },
    ),
  )

export const getPipelineJob = createServerFn({ method: 'GET' })
  .validator(jobRequest)
  .handler(async ({ data: { env, id } }) => {
    // Everything here is about the job, so any part can be the first to miss it.
    const [job, runs, schedules] = await orNotFound(
      Promise.all([
        phloApi(`api/v1/jobs/${encodeURIComponent(id)}?env=${env}`, jobSchema),
        readRuns(env, id),
        phloApi(
          `api/v1/jobs/${encodeURIComponent(id)}/schedules?env=${env}`,
          schedulesSchema,
          { env },
        ),
      ]),
    )
    return {
      job,
      runs,
      schedules: schedules.items,
      env,
      observed_at: new Date().toISOString(),
    }
  })

const jobPartitionsSchema = z.object({
  env: environmentSchema,
  job_id: z.string(),
  keys: z.array(z.string()).nullable(),
  default_key: z.string().nullable(),
})
export type JobPartitions = z.infer<typeof jobPartitionsSchema>

/** The days, or other partitions, that a run of a job can be for. */
export const getJobPartitions = createServerFn({ method: 'GET' })
  .validator(jobRequest)
  .handler(({ data: { env, id } }) =>
    phloApi(
      `api/v1/jobs/${encodeURIComponent(id)}/partitions?env=${env}`,
      jobPartitionsSchema,
      { env },
    ),
  )

export const getRunLogPage = createServerFn({ method: 'GET' })
  .validator(runLogRequest)
  .handler(async ({ data }) => readRunLogPage(data))

async function readRunLogPage({
  env,
  id,
  run,
  cursor,
}: z.infer<typeof runLogRequest>) {
  const selected = await phloApi(
    `api/v1/runs/${encodeURIComponent(run)}?env=${env}`,
    runSchema,
    { env },
  )
  if (selected.job_id !== id)
    throw new Error('The selected run belongs to a different job.')
  const page = await phloApi(
    `api/v1/runs/${encodeURIComponent(run)}/logs?env=${env}&limit=100${cursor ? `&after_cursor=${encodeURIComponent(cursor)}` : ''}`,
    eventsSchema,
    { env },
  )
  if (page.env !== env || page.run_id !== run)
    throw new Error('Run log page identity did not match the requested run.')
  if (page.truncated && !page.next_cursor)
    throw new Error('Run event cursor is unavailable.')
  if (cursor && page.next_cursor === cursor)
    throw new Error('Run event cursor did not advance.')
  return page
}

const operationRequest = z.object({
  env: environmentSchema,
  idempotency_key: z.string().uuid(),
  confirmed: z.literal(true),
})
const actionSchema = z.object({
  env: environmentSchema,
  status: z.enum(['accepted', 'skipped', 'rejected']),
})
const skippedActionSchema = z.object({
  status: z.literal('skipped'),
  message: z.string(),
})

export const launchJob = createServerFn({ method: 'POST' })
  .validator(
    operationRequest.extend({
      job_id: z.string().min(1),
      partition_key: z.string().min(1).max(256).optional(),
    }),
  )
  .handler(
    async ({ data: { env, job_id, idempotency_key, partition_key } }) => {
      const response = await phloApi(
        `api/v1/jobs/${encodeURIComponent(job_id)}/launch?env=${env}`,
        actionSchema.extend({
          result: z.union([
            z.object({ run_id: z.string(), status: z.literal('accepted') }),
            skippedActionSchema,
          ]),
        }),
        {
          env,
          body: {
            idempotency_key,
            partition_key,
            dry_run: false,
            confirmed: true,
          },
        },
      )
      if (response.status !== 'accepted' || !('run_id' in response.result))
        throw new Error('The orchestrator did not accept the job launch.')
      return { run_id: response.result.run_id }
    },
  )

export const changeSchedule = createServerFn({ method: 'POST' })
  .validator(
    operationRequest.extend({
      schedule_id: z.string().min(1),
      action: z.enum(['pause', 'resume']),
      expected_status: z.enum(['RUNNING', 'STOPPED']),
    }),
  )
  .handler(
    async ({
      data: { env, schedule_id, action, expected_status, idempotency_key },
    }) => {
      const response = await phloApi(
        `api/v1/schedules/${encodeURIComponent(schedule_id)}/${action}?env=${env}`,
        actionSchema.extend({
          result: z.object({
            status: z.literal('accepted'),
            schedule_status: z.enum(['RUNNING', 'STOPPED']),
          }),
        }),
        { env, body: { idempotency_key, expected_status, confirmed: true } },
      )
      if (response.status !== 'accepted')
        throw new Error(
          `The orchestrator did not accept the schedule ${action}.`,
        )
      return { status: response.result.schedule_status }
    },
  )

/** The states a run can be cancelled in: waiting for its turn, or at work. */
const cancellableStatusSchema = z.enum(['QUEUED', 'STARTING', 'STARTED'])

export const cancellableStatus = (status: string) =>
  cancellableStatusSchema.safeParse(status).data ?? null

export const cancelRun = createServerFn({ method: 'POST' })
  .validator(
    operationRequest.extend({
      run_id: z.string().min(1),
      expected_status: cancellableStatusSchema,
    }),
  )
  .handler(
    async ({ data: { env, run_id, expected_status, idempotency_key } }) => {
      const response = await phloApi(
        `api/v1/runs/${encodeURIComponent(run_id)}/cancel?env=${env}`,
        actionSchema.extend({
          result: z.union([
            z.object({ accepted: z.boolean() }),
            skippedActionSchema,
          ]),
        }),
        {
          env,
          body: {
            idempotency_key,
            expected_status,
            dry_run: false,
            confirmed: true,
            reason: 'Canceled by an operator in Phlo Observatory.',
          },
        },
      )
      if (
        response.status !== 'accepted' ||
        !('accepted' in response.result) ||
        !response.result.accepted
      )
        throw new Error('The orchestrator did not accept the cancellation.')
      return { accepted: true }
    },
  )

export const retryRun = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      run_id: z.string().min(1),
      expected_status: z.enum(['FAILURE', 'CANCELED']),
      idempotency_key: z.string().uuid(),
      confirmed: z.literal(true),
    }),
  )
  .handler(async ({ data }) => {
    const { env, run_id, expected_status, idempotency_key } = data
    const response = await phloApi(
      `api/v1/runs/${encodeURIComponent(run_id)}/retry?env=${env}`,
      z.object({
        env: environmentSchema,
        status: z.enum(['accepted', 'skipped', 'rejected']),
        result: z.union([
          z.object({ accepted: z.boolean(), run_id: z.string().nullable() }),
          skippedActionSchema,
        ]),
      }),
      {
        env,
        body: {
          idempotency_key,
          expected_status,
          dry_run: false,
          confirmed: true,
        },
      },
    )
    if (
      response.status !== 'accepted' ||
      !('accepted' in response.result) ||
      !response.result.accepted ||
      !response.result.run_id
    )
      throw new Error('The orchestrator did not accept the retry.')
    return { run_id: response.result.run_id }
  })
