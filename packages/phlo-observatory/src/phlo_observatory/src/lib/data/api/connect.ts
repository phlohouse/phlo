/** How tools outside the stack connect to it: endpoints and tool recipes (no secrets). */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, phloApi } from './client'

const credentialSchema = z.object({
  sign_in: z.enum(['none', 'password', 'token', 'access_key', 'file']),
  access: z.enum(['read', 'write']),
  user: z.string().nullable(),
  secret: z.string().nullable(),
})
const endpointSchema = z.object({
  name: z.string(),
  protocol: z.string(),
  title: z.string(),
  url: z.string(),
  credential: credentialSchema,
  host: z.string().nullable(),
  port: z.number().int().nullable(),
  tls: z.boolean(),
  properties: z.record(z.string(), z.string()),
  ca_file: z.string().nullable(),
  warnings: z.array(z.string()),
  hints: z.array(z.string()),
})
const recipeSchema = z.object({
  endpoint: z.string(),
  steps: z.array(z.string()),
  fields: z.array(z.object({ label: z.string(), value: z.string() })),
  snippet: z.string().nullable(),
  snippet_language: z.string().nullable(),
  notes: z.array(z.string()),
  secrets: z.array(z.string()),
})
const clientSchema = z.object({
  name: z.string(),
  title: z.string(),
  category: z.enum(['bi', 'sql', 'engine']),
  protocols: z.array(z.string()),
  description: z.string(),
  docs_url: z.string().nullable(),
  recipe: recipeSchema.nullable(),
  unavailable: z.string().nullable(),
  advice: z.string().nullable(),
})
const planSchema = z.object({
  env: environmentSchema,
  endpoints: z.array(endpointSchema),
  clients: z.array(clientSchema),
  reader: z.boolean(),
  query_auth: z.boolean(),
  problems: z.array(z.string()),
})
export type ConnectPlan = z.infer<typeof planSchema>
export type ConnectEndpoint = z.infer<typeof endpointSchema>
export type ConnectClient = z.infer<typeof clientSchema>

export const getConnectPlan = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/connect?env=${env}`, planSchema, { env }),
  )
