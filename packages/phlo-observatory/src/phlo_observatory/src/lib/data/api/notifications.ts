/** Loads what someone should know about, failed loads, alerts and incidents, and keeps what they read. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { failureReasonSchema } from './activity'
import { environmentSchema, phloApi } from './client'

const viewSchema = z.enum(['for_you', 'watching', 'all'])
const failedLoadSchema = z.object({
  type: z.literal('failed_load'),
  id: z.string(),
  reason: failureReasonSchema,
  /** Since when it stops something without a break. */
  occurred_at: z.string(),
  read: z.boolean(),
})
const incidentSchema = z.object({
  type: z.literal('incident'),
  id: z.string(),
  incident_id: z.string(),
  title: z.string(),
  asset_id: z.string(),
  /** Of the table, where it is about one. */
  domain: z.string().nullable(),
  actor: z.string(),
  /** Their email address, or their id where phlo knows no other name. */
  actor_name: z.string(),
  kind: z.string(),
  occurred_at: z.string(),
  read: z.boolean(),
})
const alertSchema = z.object({
  type: z.literal('alert'),
  id: z.string(),
  /** Such as check_failed or service_unhealthy. */
  kind: z.string(),
  title: z.string(),
  message: z.string(),
  severity: z.string(),
  asset_id: z.string().nullable(),
  domain: z.string().nullable(),
  run_id: z.string().nullable(),
  /** The last time, and how often in the last week. */
  occurred_at: z.string(),
  times: z.number().int().positive(),
  /** Since when it is well again, for what phlo keeps looking at. */
  over_at: z.string().nullable(),
  read: z.boolean(),
})
const itemSchema = z.discriminatedUnion('type', [
  alertSchema,
  failedLoadSchema,
  incidentSchema,
])
const pageSchema = z.object({
  env: environmentSchema,
  view: viewSchema,
  observed_at: z.string(),
  items: z.array(itemSchema),
  /** False when the runs could not be read, so failed loads may be missing. */
  loads_known: z.boolean(),
  unread: z.number().int().nonnegative(),
  truncated: z.boolean(),
  next_cursor: z.string().nullable().optional(),
})
export type AlertItem = z.infer<typeof alertSchema>
export type FailedLoadItem = z.infer<typeof failedLoadSchema>
export type IncidentItem = z.infer<typeof incidentSchema>
export type NotificationItem = z.infer<typeof itemSchema>
export type NotificationPage = z.infer<typeof pageSchema>
export type NotificationView = z.infer<typeof viewSchema>
export const getNotifications = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      env: environmentSchema,
      view: viewSchema.default('for_you'),
      after: z.string().optional(),
      unread_only: z.boolean().optional(),
      /** The domains that someone chose as theirs. */
      domains: z.array(z.string()).max(100).optional(),
      limit: z.number().int().min(1).max(100).default(100),
      /** The page is out of sight, so this is not a visit. */
      hidden: z.boolean().optional(),
    }),
  )
  .handler(({ data }) => {
    const params = new URLSearchParams({
      env: data.env,
      view: data.view,
      limit: String(data.limit),
      ...(data.after ? { after: data.after } : {}),
      ...(data.unread_only ? { unread_only: 'true' } : {}),
    })
    for (const domain of data.domains ?? []) params.append('domain', domain)
    return phloApi(`/api/v1/notifications?${params}`, pageSchema, {
      env: data.env,
      ...(data.hidden ? { headers: { 'phlo-nobody-looks': '1' } } : {}),
      // The first look at a week of runs can take a while.
      timeoutMs: 30_000,
    })
  })
export const markNotificationsRead = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      eventIds: z.array(z.string().min(1).max(128)).min(1).max(100),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/notifications/read-state?env=${data.env}`,
      z.object({ event_ids: z.array(z.string()) }),
      {
        env: data.env,
        method: 'PUT',
        headers: { 'x-phlo-intent': 'notifications.mark-read' },
        body: { event_ids: data.eventIds },
      },
    ),
  )
export const getIncidentSubscription = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, id: z.string().min(1) }))
  .handler(({ data }) =>
    phloApi(
      `/api/v1/incidents/${encodeURIComponent(data.id)}/subscriptions?env=${data.env}`,
      z.object({ incident_id: z.string(), subscribed: z.boolean() }),
      { env: data.env },
    ),
  )
