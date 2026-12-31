/** Reads what agents asked for, carries a person's yes or no, and says what agents may do. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { aboutThePage, orNotFound, phloApi, query } from './client'
import { inEnv, jobSchema } from './host'

const requestStateSchema = z.enum([
  'pending',
  'running',
  'paused',
  'done',
  'failed',
  'rejected',
  'stopped',
  'expired',
])
export type RequestState = z.infer<typeof requestStateSchema>

const stepInShortSchema = z.object({
  number: z.number().int().positive(),
  title: z.string(),
  target: z.string().nullable(),
  area: z.string(),
  ends: z.boolean(),
  state: z.enum(['waiting', 'running', 'done', 'failed', 'skipped']),
})

const inShort = {
  id: z.string(),
  title: z.string(),
  why: z.string(),
  asked_name: z.string(),
  /** The program that it came through, such as `mcp`. */
  through: z.string(),
  asked_at: z.string(),
  state: requestStateSchema,
  /** It ran because the project lets it, and nobody looked. */
  by_itself: z.boolean(),
  ahead: z.boolean(),
  decided_name: z.string().nullable(),
  decided_at: z.string().nullable(),
  finished_at: z.string().nullable(),
  reason: z.string().nullable(),
}

const requestsSchema = z.object({
  items: z.array(
    z.object({
      ...inShort,
      said: z.string().nullable(),
      steps: z.array(stepInShortSchema),
    }),
  ),
  waiting: z.number().int().nonnegative(),
})
export type AgentRequests = z.infer<typeof requestsSchema>
export type RequestInShort = AgentRequests['items'][number]

const stepSchema = stepInShortSchema.extend({
  action: z.string(),
  arguments: z.record(z.string(), z.json()),
  /** The words to sign it with, when it needs a signature. */
  sign_with: z.string().nullable(),
  /** What only the person can give, such as a password. */
  secrets: z.array(z.string()),
  /** Those of them that it can do without. */
  optional: z.array(z.string()),
  changes: z.array(
    z.object({
      label: z.string(),
      before: z.string().nullable(),
      after: z.string().nullable(),
    }),
  ),
  /** What the action itself said that it would do. */
  foretold: z.json(),
  said: z.string().nullable(),
  result: z.json(),
})
export type RequestStep = z.infer<typeof stepSchema>

const requestSchema = z.object({
  ...inShort,
  steps: z.array(stepSchema),
  undoes: z.string().nullable(),
  undone_by: z.string().nullable(),
  /** phlo started again between two steps, and what was approved covers the next one. */
  interrupted: z.boolean(),
  /** What undoing it would do. Null when phlo has no way back. */
  way_back: z.array(z.string()).nullable(),
  /** Answers that only the person who approved it can read, and only now, by step. */
  shown_once: z.record(z.string(), z.json()),
})
export type AgentRequest = z.infer<typeof requestSchema>

const levelSchema = z.enum(['auto', 'ask', 'never'])
export type AgentLevel = z.infer<typeof levelSchema>

const actionsSchema = z.object({
  items: z.array(
    z.object({
      name: z.string(),
      title: z.string(),
      does: z.string(),
      area: z.string(),
      level: levelSchema,
      may_be_auto: z.boolean(),
      ends: z.boolean(),
    }),
  ),
})
export type AgentAction = z.infer<typeof actionsSchema>['items'][number]

const idSchema = z.string().regex(/^[0-9a-f]{32}$/)
const ofOne = inEnv.extend({ id: idSchema })

/** Only how many wait, for the number in the menu. */
export const readWaiting = (env: string) =>
  phloApi(
    'api/v1/action-requests?limit=1',
    requestsSchema.pick({ waiting: true }),
    { env },
  )

export const getAgentRequests = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    phloApi('api/v1/action-requests?limit=200', requestsSchema, { env }),
  )

export const getAgentRequest = createServerFn({ method: 'GET' })
  .validator(ofOne)
  .handler(({ data: { env, id } }) =>
    orNotFound(phloApi(`api/v1/action-requests/${id}`, requestSchema, { env })),
  )

export const decideAgentRequest = createServerFn({ method: 'POST' })
  .validator(
    ofOne.extend({
      decision: z.enum(['approve', 'reject', 'go_on']),
      reason: z.string().max(2000).optional(),
      words: z.string().min(1).max(4000).optional(),
      secrets: z.record(z.string(), z.string()).optional(),
      run_all: z.boolean().optional(),
    }),
  )
  .handler(({ data: { env, id, ...body } }) =>
    phloApi(`api/v1/action-requests/${id}/decide`, requestSchema, {
      env,
      body,
      // Some of what it can ask for works only at the lakehouse's own computer.
      headers: aboutThePage(),
    }),
  )

export const undoAgentRequest = createServerFn({ method: 'POST' })
  .validator(ofOne)
  .handler(({ data: { env, id } }) =>
    phloApi(`api/v1/action-requests/${id}/undo`, requestSchema, {
      env,
      method: 'POST',
      headers: aboutThePage(),
    }),
  )

/** Everything that an agent can ask for, with what happens then. */
export const getAgentActions = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(async ({ data: { env } }) => {
    const { items } = await phloApi(
      `api/v1/actions?${query({ changes: true, limit: 500 })}`,
      actionsSchema,
      { env },
    )
    return items
  })

export const saveAgentLevels = createServerFn({ method: 'POST' })
  .validator(inEnv.extend({ levels: z.record(z.string(), levelSchema) }))
  .handler(({ data: { env, levels } }) =>
    phloApi('api/v1/agents/levels', jobSchema, {
      env,
      method: 'PUT',
      body: { levels },
    }),
  )
