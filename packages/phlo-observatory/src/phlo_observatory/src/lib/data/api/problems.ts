/** What needs someone: who is on it, their notes, and what they do about it. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, phloApi, query } from './client'
import { queryResultSchema } from './query'

const personSchema = z.object({
  id: z.string(),
  name: z.string(),
  you: z.boolean(),
})
const when = z.string().datetime({ offset: true })
const count = z.number().int().nonnegative()
const noteSchema = z.object({
  id: z.string(),
  by: personSchema,
  /** An assistant wrote it for them. */
  by_assistant: z.boolean(),
  at: when,
  text: z.string(),
})
/** Where it is followed outside phlo. */
export const issueSchema = z.object({
  tracker: z.string(),
  label: z.string(),
  url: z.string(),
})
/** Where something can be seen: its id, name or path, or the SQL of a query. */
const sourceSchema = z.object({
  kind: z.enum(['run', 'table', 'file', 'problem', 'change', 'query']),
  of: z.string(),
})
const evidenceSchema = z.object({
  says: z.string(),
  source: sourceSchema.nullable(),
})
/** What was found out about a problem. */
export const foundSchema = z.object({
  headline: z.string(),
  why: z.string(),
  evidence: z.array(evidenceSchema),
  /** What only a person can say, or nothing. */
  needs: z.string(),
})
const findingSchema = foundSchema.extend({
  by: personSchema,
  at: when,
  requests: z.array(z.string()),
  /** Otherwise an agent or a person found it. */
  from_ask_phlo: z.boolean(),
  /** The question behind it, for the person who asked it. */
  ask: z.string().nullable(),
  /** It rests on rows, so nobody else sees it. */
  only_you: z.boolean(),
})
/** Facts for a report. */
export const factsSchema = z.object({ facts: z.array(evidenceSchema) })
export const problemSchema = z.object({
  id: z.string(),
  kind: z.enum(['load', 'check', 'late', 'report']),
  title: z.string(),
  says: z.string(),
  /** What the pages about failures call the reason that loads fail for. */
  reason_id: z.string().nullable(),
  check: z.string().nullable(),
  failed_rows: count.nullable(),
  all_rows: count.nullable(),
  /** In how many loads in a row the check failed. */
  times: count.nullable(),
  /** When a late table should have been there, and what it shows data from. */
  due_at: when.nullable(),
  updated_at: when.nullable(),
  /** A few of the tables that it is about. */
  tables: z.array(z.string()),
  table_count: count,
  domains: z.array(z.string()),
  run_id: z.string().nullable(),
  began_at: when,
  reporter: personSchema.nullable(),
  taker: personSchema.nullable(),
  taken_at: when.nullable(),
  ended_at: when.nullable(),
  /** Null where phlo saw by itself that it was over. */
  ended_by: personSchema.nullable(),
  solved: z.string().nullable(),
  issue: issueSchema.nullable(),
  notes: count,
  paused: count,
  watching: z.boolean(),
})
export const problemPageSchema = z.object({
  env: environmentSchema,
  /** When phlo last looked at what is wrong. */
  observed_at: when.nullable(),
  items: z.array(problemSchema),
  next_cursor: z.string().nullable(),
})
export const detailSchema = problemSchema.extend({
  env: environmentSchema,
  all_tables: z.array(z.string()),
  owner: z.string().nullable(),
  all_notes: z.array(noteSchema),
  paused_schedules: z.array(
    z.object({
      schedule_id: z.string(),
      by: personSchema,
      at: when,
      error: z.string().nullable(),
    }),
  ),
  /** The earlier times that the same thing was wrong, the latest first. */
  earlier: z.array(
    z.object({
      id: z.string(),
      began_at: when,
      ended_at: when.nullable(),
      taker: personSchema.nullable(),
      solved: z.string().nullable(),
      notes: z.array(noteSchema),
    }),
  ),
  signature_needed: z.boolean(),
  version: z.string(),
  /** The rows that fail its check, as SQL. */
  check_sql: z.string().nullable(),
  finding: findingSchema.nullable(),
})
const schedulesSchema = z.object({
  items: z.array(
    z.object({
      schedule_id: z.string(),
      job_id: z.string(),
      running: z.boolean(),
      next_at: when.nullable(),
      tables: z.array(z.string()),
    }),
  ),
})
const changesSchema = z.object({
  items: z.array(
    z.object({
      commit: z.string(),
      at: when,
      by: z.string(),
      about: z.string(),
      path: z.string(),
      asset_id: z.string(),
      lines: z.string().nullable(),
    }),
  ),
})

export type Person = z.infer<typeof personSchema>
export type ProblemNote = z.infer<typeof noteSchema>
export type Problem = z.infer<typeof problemSchema>
export type ProblemDetail = z.infer<typeof detailSchema>
export type Found = z.infer<typeof foundSchema>
export type Evidence = z.infer<typeof evidenceSchema>
export type Source = z.infer<typeof sourceSchema>
export type WaitingSchedule = z.infer<typeof schedulesSchema>['items'][number]
export type CodeChange = z.infer<typeof changesSchema>['items'][number]

export const readProblems = (
  env: string,
  filter: {
    state?: 'open' | 'over' | 'all'
    asset?: string
    reason?: string
    limit?: number
  } = {},
) =>
  phloApi(`api/v1/problems?${query({ env, ...filter })}`, problemPageSchema, {
    env,
    // The first look at what is wrong can take a while.
    timeoutMs: 30_000,
  })

/** What a table had, the latest first. */
export const getProblemsOf = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, asset: z.string().min(1) }))
  .handler(({ data: { env, asset } }) =>
    readProblems(env, { state: 'all', asset, limit: 100 }),
  )

/** Those that are over, the latest to begin first. */
export const getSolvedProblems = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) =>
    readProblems(env, { state: 'over', limit: 100 }),
  )

const one = z.object({ env: environmentSchema, id: z.string().min(1) })
const readProblem = (env: string, id: string) =>
  phloApi(
    `/api/v1/problems/${encodeURIComponent(id)}?${query({ env })}`,
    detailSchema,
    { env },
  )

export const getProblem = createServerFn({ method: 'GET' })
  .validator(one)
  .handler(({ data: { env, id } }) => readProblem(env, id))

/** The latest time that loads failed for a reason, or null before phlo has noted it. */
export const getProblemOfReason = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, reason: z.string().min(1) }))
  .handler(async ({ data: { env, reason } }) => {
    const page = await readProblems(env, { state: 'all', reason, limit: 1 })
    const latest = page.items.at(0)
    return latest ? readProblem(env, latest.id) : null
  })

export const getProblemSchedules = createServerFn({ method: 'GET' })
  .validator(one)
  .handler(({ data: { env, id } }) =>
    phloApi(
      `/api/v1/problems/${encodeURIComponent(id)}/schedules?${query({ env })}`,
      schedulesSchema,
      { env },
    ),
  )

export const getChangesBefore = createServerFn({ method: 'GET' })
  // The lines are for people who may read the project's code.
  .validator(one.extend({ lines: z.boolean().optional() }))
  .handler(({ data: { env, id, lines } }) =>
    phloApi(
      `/api/v1/problems/${encodeURIComponent(id)}/changes?${query({ env, lines })}`,
      changesSchema,
      {
        env,
        timeoutMs: 30_000,
      },
    ),
  )

/** What changed in the code of one table in the last week, line by line. */
export const getChangesOf = createServerFn({ method: 'GET' })
  .validator(
    z.object({ env: environmentSchema, asset: z.string().min(1).max(500) }),
  )
  .handler(({ data: { env, asset } }) =>
    phloApi(
      `/api/v1/problems/changes?${query({ env, asset, lines: true })}`,
      changesSchema,
      { env, timeoutMs: 30_000 },
    ),
  )

/** Everyone who can take a problem over. */
export const getProblemPeople = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) =>
    phloApi(
      `api/v1/problems/people?${query({ env })}`,
      z.object({ items: z.array(personSchema) }),
      { env },
    ),
  )

const failingRows = 20
/** A few of the rows that fail a check now. */
export const getFailingRows = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, sql: z.string().min(1) }))
  .handler(({ data: { env, sql } }) =>
    phloApi(`api/v1/queries/rows?${query({ env })}`, queryResultSchema, {
      env,
      method: 'POST',
      body: { sql, row_limit: failingRows, read_only: true },
      timeoutMs: 30_000,
    }),
  )

const text = z.string().trim().max(10_000)
/** Everything that people do about a problem. */
const changeSchema = z.discriminatedUnion('do', [
  z.object({
    do: z.literal('take'),
    /** The id of who takes it over. Oneself without it. */
    to: z.string().optional(),
    /** Who was on it when they pressed the button. */
    instead_of: z.string().optional(),
  }),
  z.object({ do: z.literal('let-go') }),
  z.object({ do: z.literal('watching'), watching: z.boolean() }),
  z.object({
    do: z.literal('notes'),
    text: text.min(1),
    by_assistant: z.boolean().optional(),
  }),
  z.object({ do: z.literal('check') }),
  z.object({
    do: z.literal('pause'),
    schedule_ids: z.array(z.string()).optional(),
  }),
  z.object({ do: z.literal('start') }),
  z.object({ do: z.literal('reopen') }),
])
export type ProblemChange = z.infer<typeof changeSchema>

/** The last part of the address for each. */
const posted = {
  take: 'take',
  'let-go': 'let-go',
  notes: 'notes',
  check: 'check',
  pause: 'pause',
  start: 'start',
  reopen: 'reopen',
} as const

export const changeProblem = createServerFn({ method: 'POST' })
  .validator(one.extend({ key: z.string().min(1), change: changeSchema }))
  .handler(({ data: { env, id, key, change } }) => {
    const { do: what, ...body } = change
    // Checks run in the lakehouse, and each schedule is paused by the orchestrator.
    const how = { env, idempotencyKey: key, body, timeoutMs: 60_000 }
    return what === 'watching'
      ? phloApi(
          `/api/v1/problems/${encodeURIComponent(id)}/watching?${query({ env })}`,
          detailSchema,
          { ...how, method: 'PUT' },
        )
      : phloApi(
          `/api/v1/problems/${encodeURIComponent(id)}/${posted[what]}?${query({ env })}`,
          detailSchema,
          { ...how, method: 'POST' },
        )
  })

export const removeProblemNote = createServerFn({ method: 'POST' })
  .validator(one.extend({ note: z.string().min(1) }))
  .handler(({ data: { env, id, note } }) =>
    phloApi(
      `/api/v1/problems/${encodeURIComponent(id)}/notes/${encodeURIComponent(note)}?${query({ env })}`,
      detailSchema,
      {
        env,
        method: 'DELETE',
      },
    ),
  )

export const reportProblem = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      key: z.string().min(1),
      asset_id: z.string().min(1),
      title: z.string().trim().min(1).max(200),
      says: text,
      /** What Ask phlo looked up. They become a note. */
      facts: z.array(z.string().min(1).max(1000)).max(10).optional(),
    }),
  )
  .handler(({ data: { env, key, ...body } }) =>
    phloApi(`api/v1/problems?${query({ env })}`, detailSchema, {
      env,
      method: 'POST',
      idempotencyKey: key,
      body,
    }),
  )

/** Closes a report. In a regulated project the words are signed first. */
export const solveProblem = createServerFn({ method: 'POST' })
  .validator(
    one.extend({
      key: z.string().min(1),
      what_it_was: text,
      /** The version that they sign, where a signature is needed. */
      sign: z.string().optional(),
    }),
  )
  .handler(async ({ data: { env, id, key, what_it_was, sign } }) => {
    const signature =
      sign === undefined
        ? null
        : await phloApi(
            'api/v1/signatures',
            z.object({ signature_id: z.string() }),
            {
              method: 'POST',
              env,
              idempotencyKey: `signature:${key}`,
              body: {
                action: 'problem.solve',
                target_type: 'problem',
                target_id: `${env}:${id}`,
                target_version: sign,
                meaning: 'approved',
                justification: what_it_was,
              },
            },
          )
    return phloApi(
      `/api/v1/problems/${encodeURIComponent(id)}/solve?${query({ env })}`,
      detailSchema,
      {
        env,
        method: 'POST',
        idempotencyKey: key,
        body: { what_it_was, signature_id: signature?.signature_id },
      },
    )
  })
