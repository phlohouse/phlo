/** Validates and executes incident, follow-up, and subscription operations. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, orNotFound, phloApi } from './client'
import { getAssetDetail } from './assets'
import { runSchema } from './jobs'

const statusSchema = z.enum(['open', 'acknowledged', 'resolved'])
export const severitySchema = z.enum(['low', 'medium', 'high'])
export const incidentSchema = z.object({
  id: z.string().min(1),
  asset_id: z.string().min(1),
  kind: z.string().min(1),
  title: z.string().min(1),
  status: statusSchema,
  owner: z.string().nullable(),
  version: z.number().int().nonnegative(),
  created_at: z.string().datetime({ offset: true }),
  updated_at: z.string().datetime({ offset: true }),
  severity: severitySchema.default('medium'),
  asset_ids: z.array(z.string()).default([]),
  layers: z.array(z.string()).default([]),
  description: z.string().default(''),
  notify_qa: z.boolean().default(false),
  pause_downstream: z.boolean().default(false),
  effects: z
    .array(
      z.object({
        id: z.string(),
        kind: z.enum(['notification', 'pause', 'resume']),
        status: z.enum(['pending', 'delivering', 'delivered', 'failed']),
        attempts: z.number().int(),
        error: z.string().nullable(),
        /** What a pause is for, or what was started again. Null for a notification. */
        schedules: z.array(z.string()).nullable(),
        held: z.boolean(),
      }),
    )
    .default([]),
})
const incidentPageSchema = z.object({
  env: environmentSchema,
  items: z.array(incidentSchema),
  next_cursor: z.string().nullable(),
})
const timelineSchema = z.object({
  items: z.array(
    z.object({
      id: z.string(),
      actor: z.string(),
      /** Their email address, or their id where phlo knows no other name. */
      actor_name: z.string(),
      kind: z.string(),
      payload: z.record(z.string(), z.json()),
      occurred_at: z.string().datetime({ offset: true }),
    }),
  ),
})
export const followUpSchema = z.object({
  id: z.string(),
  description: z.string(),
  due_at: z.string().datetime({ offset: true }).nullable(),
  completed_at: z.string().datetime({ offset: true }).nullable(),
})
const followUpsSchema = z.object({ items: z.array(followUpSchema) })
const assetRunsSchema = z.object({
  env: environmentSchema,
  asset_id: z.string(),
  items: z.array(runSchema),
  next_cursor: z.string().nullable(),
})
const subscriptionSchema = z.object({
  incident_id: z.string(),
  subscribed: z.boolean(),
})
const signatureSchema = z.object({ signature_id: z.string().min(1) })
const jsonText = <T>(schema: z.ZodType<T>) =>
  z.string().transform((text, context) => {
    try {
      return schema.parse(JSON.parse(text))
    } catch {
      context.addIssue({ code: 'custom', message: 'Invalid API response' })
      return z.NEVER
    }
  })

export type IncidentRecord = z.infer<typeof incidentSchema>
export type IncidentTimelineEvent = z.infer<
  typeof timelineSchema
>['items'][number]
export type IncidentFollowUp = z.infer<typeof followUpSchema>

export function incidentOperationKey(
  env: string,
  incidentId: string,
  action: string,
  intent: string,
) {
  const storageKey = `phlo:incident:${env}:${incidentId}:${action}:${intent}`
  const existing = sessionStorage.getItem(storageKey)
  if (existing) return existing
  const key = crypto.randomUUID()
  sessionStorage.setItem(storageKey, key)
  return key
}

export function clearIncidentOperationKey(
  env: string,
  incidentId: string,
  action: string,
  intent: string,
) {
  sessionStorage.removeItem(
    `phlo:incident:${env}:${incidentId}:${action}:${intent}`,
  )
}

const detailInput = z.object({ env: environmentSchema, id: z.string().min(1) })
const schemaDecisionInput = z.object({
  source_ref: z.string().trim().min(1).max(256),
  target_ref: z.string().trim().min(1).max(256),
  source_hash: z.string().trim().min(1).max(256),
  target_hash: z.string().trim().min(1).max(256),
  table_key: z.string().trim().min(1).max(512),
  columns: z
    .record(z.string().trim().min(1).max(512), z.enum(['source', 'target']))
    .refine(
      (columns) =>
        Object.keys(columns).length > 0 && Object.keys(columns).length <= 500,
    ),
  justification: z.string().trim().min(1).max(4000),
})
const schemaDecision = schemaDecisionInput.extend({
  id: z.string(),
  incident_id: z.string(),
  env: environmentSchema,
  actor: z.string(),
  actor_name: z.string(),
  created_at: z.string(),
})
export const getSchemaDecisions = createServerFn({ method: 'GET' })
  .validator(detailInput)
  .handler(({ data }) =>
    phloApi(
      `api/v1/incidents/${encodeURIComponent(data.id)}/schema-decisions?env=${data.env}`,
      z.object({
        env: environmentSchema,
        incident_id: z.string(),
        items: z.array(schemaDecision),
      }),
      { env: data.env },
    ),
  )
export const recordSchemaDecision = createServerFn({ method: 'POST' })
  .validator(
    detailInput.extend({
      decision: schemaDecisionInput,
      idempotencyKey: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `api/v1/incidents/${encodeURIComponent(data.id)}/schema-decisions?env=${data.env}`,
      schemaDecision,
      {
        env: data.env,
        method: 'POST',
        body: data.decision,
        idempotencyKey: data.idempotencyKey,
      },
    ),
  )

export const getIncidentList = createServerFn({ method: 'GET' })
  .validator(environmentSchema)
  .handler(async ({ data: env }) => {
    const page = await phloApi(
      `api/v1/incidents?env=${env}&limit=500`,
      incidentPageSchema,
      { env },
    )
    return {
      incidents: page.items,
      truncated: page.next_cursor !== null,
    }
  })

export const getIncidentDetail = createServerFn({ method: 'GET' })
  .validator(detailInput)
  .handler(async ({ data: { env, id } }) => {
    const encoded = encodeURIComponent(id)
    // Everything here is about the incident, so any part can be the first to miss it.
    const [incident, timeline, followUps] = await orNotFound(
      Promise.all([
        phloApi(`api/v1/incidents/${encoded}?env=${env}`, incidentSchema),
        phloApi(
          `api/v1/incidents/${encoded}/timeline?env=${env}`,
          timelineSchema,
        ),
        phloApi(
          `api/v1/incidents/${encoded}/follow-ups?env=${env}`,
          followUpsSchema,
        ),
      ]),
    )
    const assets = incident.asset_ids.length
      ? incident.asset_ids
      : [incident.asset_id]
    const runs = await Promise.all(
      [...new Set(assets)].map(async (assetId) => {
        const page = await phloApi(
          `api/v1/assets/${encodeURIComponent(assetId)}/runs?env=${env}&limit=100`,
          assetRunsSchema,
          { env },
        )
        return { items: page.items, truncated: page.next_cursor !== null }
      }),
    )
      .then((perAsset) => {
        const byId = new Map(
          perAsset
            .flatMap((page) => page.items)
            .map((run) => [run.run_id, run]),
        )
        return {
          items: [...byId.values()],
          truncated: perAsset.some((page) => page.truncated),
          error: null,
        }
      })
      .catch((error: unknown) => ({
        items: [],
        truncated: false,
        error:
          error instanceof Error
            ? error.message
            : 'Run history is unavailable.',
      }))
    const tab = incident.kind.toLowerCase().includes('schema')
      ? 'columns'
      : /audit|check|quality/.test(incident.kind.toLowerCase())
        ? 'checks'
        : 'overview'
    const investigation = await getAssetDetail({
      data: { env, id: incident.asset_id, tab },
    }).catch((error: unknown) => ({
      kind: 'unavailable' as const,
      message:
        error instanceof Error
          ? error.message
          : 'Asset investigation is unavailable.',
    }))
    return {
      incident,
      timeline: timeline.items,
      followUps: followUps.items,
      runs,
      investigation,
    }
  })

export const createIncident = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      idempotency_key: z.string().min(1),
      asset_id: z.string().min(1).max(512),
      kind: z.string().min(1).max(100),
      title: z.string().min(1).max(500),
      evidence_id: z.string().min(1).max(512),
      evidence: z.record(z.string(), z.json()),
      severity: severitySchema,
      owner: z.string().max(512).nullable(),
      asset_ids: z.array(z.string().min(1).max(512)).min(1).max(100),
      description: z.string().max(10000),
      notify_qa: z.boolean(),
      pause_downstream: z.boolean(),
    }),
  )
  .handler(({ data }) =>
    phloApi(`api/v1/incidents?env=${data.env}`, jsonText(incidentSchema), {
      method: 'POST',
      env: data.env,
      idempotencyKey: data.idempotency_key,
      responseType: 'text',
      body: {
        asset_id: data.asset_id,
        kind: data.kind,
        title: data.title,
        evidence_id: data.evidence_id,
        evidence: data.evidence,
        severity: data.severity,
        owner: data.owner,
        asset_ids: data.asset_ids,
        description: data.description,
        notify_qa: data.notify_qa,
        pause_downstream: data.pause_downstream,
      },
    }),
  )

async function patchIncident(
  data: z.infer<typeof updateInput>,
): Promise<IncidentRecord> {
  return phloApi(
    `api/v1/incidents/${encodeURIComponent(data.id)}?env=${data.env}`,
    incidentSchema,
    {
      method: 'PATCH',
      body: data.update,
      idempotencyKey: data.idempotency_key,
      headers: { 'if-match': String(data.version) },
    },
  )
}

const updateInput = z.object({
  env: environmentSchema,
  id: z.string().min(1),
  version: z.number().int().nonnegative(),
  idempotency_key: z.string().min(1),
  update: z
    .object({
      status: statusSchema.optional(),
      owner: z.string().max(512).nullable().optional(),
      comment: z.string().max(10_000).optional(),
      signature_id: z.string().min(1).max(100).optional(),
      severity: severitySchema.optional(),
      asset_ids: z.array(z.string().min(1).max(512)).min(1).max(100).optional(),
      description: z.string().max(10000).optional(),
      notify_qa: z.boolean().optional(),
      pause_downstream: z.boolean().optional(),
      query_id: z.string().min(1).max(100).optional(),
      retry_effects: z.boolean().optional(),
    })
    .refine((value) => Object.keys(value).length > 0),
})

export const updateIncident = createServerFn({ method: 'POST' })
  .validator(updateInput)
  .handler(({ data }) => patchIncident(data))

export const setIncidentSubscription = createServerFn({ method: 'POST' })
  .validator(
    detailInput.extend({
      subscribed: z.boolean(),
      idempotency_key: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `api/v1/incidents/${encodeURIComponent(data.id)}/subscriptions?env=${data.env}&subscribed=${data.subscribed}`,
      jsonText(subscriptionSchema),
      {
        method: 'PUT',
        env: data.env,
        idempotencyKey: data.idempotency_key,
        responseType: 'text',
        body: {},
      },
    ),
  )

export const createFollowUp = createServerFn({ method: 'POST' })
  .validator(
    detailInput.extend({
      description: z.string().min(1).max(4000),
      due_at: z.string().datetime().nullable(),
      idempotency_key: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `api/v1/incidents/${encodeURIComponent(data.id)}/follow-ups?env=${data.env}`,
      jsonText(followUpSchema),
      {
        method: 'POST',
        env: data.env,
        idempotencyKey: data.idempotency_key,
        responseType: 'text',
        body: { description: data.description, due_at: data.due_at },
      },
    ),
  )

export const updateFollowUp = createServerFn({ method: 'POST' })
  .validator(
    detailInput.extend({
      follow_up_id: z.string().min(1),
      completed: z.boolean(),
      idempotency_key: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `api/v1/incidents/${encodeURIComponent(data.id)}/follow-ups/${encodeURIComponent(data.follow_up_id)}?env=${data.env}`,
      jsonText(followUpSchema),
      {
        method: 'PATCH',
        env: data.env,
        idempotencyKey: data.idempotency_key,
        responseType: 'text',
        body: { completed: data.completed },
      },
    ),
  )

export const resolveIncident = createServerFn({ method: 'POST' })
  .validator(
    detailInput.extend({
      version: z.number().int().nonnegative(),
      comment: z.string().trim().min(1).max(4000),
      idempotency_key: z.string().min(1),
    }),
  )
  .handler(async ({ data }) => {
    const signature = await phloApi(
      'api/v1/signatures',
      jsonText(signatureSchema),
      {
        method: 'POST',
        env: data.env,
        responseType: 'text',
        idempotencyKey: `signature:${data.idempotency_key}`,
        body: {
          action: 'incident.resolve',
          target_type: 'incident',
          target_id: `${data.env}:${data.id}`,
          target_version: String(data.version),
          meaning: 'approved',
          justification: data.comment,
        },
      },
    )
    return patchIncident({
      ...data,
      update: {
        status: 'resolved',
        comment: data.comment,
        signature_id: signature.signature_id,
      },
    })
  })
