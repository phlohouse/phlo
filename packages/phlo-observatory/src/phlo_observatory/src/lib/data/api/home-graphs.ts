/** The graphs on Home: which ones the project chose, or phlo picked, with their numbers. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { savedWordsSchema } from './assistant'
import { phloApi } from './client'
import { forAdmins, inEnv } from './host'

const orders = ['largest', 'smallest', 'name'] as const
/** As it is in the project's observatory/home.yml. What is null, phlo works out. */
const graphSchema = z.object({
  metric: z.string(),
  by: z.string().nullable().default(null),
  title: z.string().nullable().default(null),
  days: z.number().int().nullable().default(null),
  order: z.enum(orders).nullable().default(null),
  most: z.number().int().nullable().default(null),
  share: z.boolean().default(false),
})
const viewSchema = z.object({
  graph: graphSchema,
  label: z.string().nullable(),
  description: z.string().nullable(),
  by_label: z.string().nullable(),
  // The parts of an average, or of a percentage, do not add up to the whole.
  adds_up: z.boolean(),
  days: z.number().int().nullable(),
  order: z.enum(orders).nullable(),
  most: z.number().int().nullable(),
  since: z.string().nullable(),
  until: z.string().nullable(),
  by_day: z.array(z.object({ day: z.string(), value: z.number().nullable() })),
  parts: z.array(z.object({ name: z.string(), value: z.number().nullable() })),
  // They follow on each other, such as the hours of a day.
  steps: z.boolean(),
  more: z.boolean(),
  said: z.string().nullable(),
})
const graphsSchema = z.object({
  chosen: z.boolean(),
  revision: z.string(),
  total: z.number().int().nonnegative(),
  today: z.string(),
  counted_at: z.string(),
  graphs: z.array(viewSchema),
})
export type HomeGraph = z.infer<typeof graphSchema>
export type HomeGraphView = z.infer<typeof viewSchema>
export type HomeGraphs = z.infer<typeof graphsSchema>

/** Null in `found` for someone who may not query. */
export const getHomeGraphs = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(async ({ data: { env } }) => ({
    found: await forAdmins(
      phloApi(`api/v1/home/graphs?env=${env}`, graphsSchema, {
        env,
        timeoutMs: 60_000,
      }),
    ),
  }))

/** One graph with its numbers, before it is on Home. */
export const tryHomeGraph = createServerFn({ method: 'POST' })
  .validator(inEnv.extend({ graph: graphSchema }))
  .handler(({ data: { env, graph } }) =>
    phloApi(`api/v1/home/graphs/try?env=${env}`, viewSchema, {
      env,
      body: graph,
      timeoutMs: 60_000,
    }),
  )

/** Chooses them for everyone in the project. Null leaves the choice to phlo. */
export const saveHomeGraphs = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      graphs: z.array(graphSchema).max(24).nullable(),
      revision: z.string(),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(`api/v1/home/graphs?env=${env}`, savedWordsSchema, {
      env,
      body,
      timeoutMs: 120_000,
    }),
  )
