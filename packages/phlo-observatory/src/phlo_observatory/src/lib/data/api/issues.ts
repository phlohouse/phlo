/** Issues in the tracker where the team keeps its work, about a problem or a wish. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, phloApi, query } from './client'
import { detailSchema, issueSchema } from './problems'

const trackersSchema = z.object({
  items: z.array(
    z.object({
      name: z.string(),
      title: z.string(),
      /** Who can read an issue there, as a sentence. */
      readers: z.string(),
      /** What it still needs before it can make issues. */
      needs: z.string().nullable(),
      missing_secrets: z.array(z.string()),
    }),
  ),
})
const placesSchema = z.object({
  items: z.array(z.object({ id: z.string(), label: z.string() })),
})
const draftSchema = z.object({
  title: z.string(),
  text: z.string(),
  /** What it gives away to whoever reads it. */
  holds: z.string(),
})
export type Tracker = z.infer<typeof trackersSchema>['items'][number]
export type IssueDraft = z.infer<typeof draftSchema>
export type Issue = z.infer<typeof issueSchema>

export const getTrackers = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema }))
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/issue-trackers?${query({ env })}`, trackersSchema, { env }),
  )

// The tracker is another service, somewhere else.
const timeoutMs = 60_000

/** The repositories or projects that issues can go to, the usual one first. */
export const getPlaces = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, tracker: z.string().min(1) }))
  .handler(({ data: { env, tracker } }) =>
    phloApi(
      `/api/v1/issue-trackers/${encodeURIComponent(tracker)}/places?${query({ env })}`,
      placesSchema,
      { env, timeoutMs },
    ),
  )

export const getIssueDraft = createServerFn({ method: 'GET' })
  .validator(z.object({ env: environmentSchema, id: z.string().min(1) }))
  .handler(({ data: { env, id } }) =>
    phloApi(
      `/api/v1/problems/${encodeURIComponent(id)}/issue?${query({ env })}`,
      draftSchema,
      { env },
    ),
  )

const writtenSchema = z.object({
  env: environmentSchema,
  key: z.string().min(1),
  tracker: z.string().min(1),
  place: z.string().min(1),
  title: z.string().trim().min(1).max(250),
  text: z.string().max(50_000),
})

export const createIssue = createServerFn({ method: 'POST' })
  .validator(writtenSchema.extend({ id: z.string().min(1) }))
  .handler(({ data: { env, key, id, ...body } }) =>
    phloApi(
      `/api/v1/problems/${encodeURIComponent(id)}/issue?${query({ env })}`,
      detailSchema,
      { env, method: 'POST', idempotencyKey: key, body, timeoutMs },
    ),
  )

/** Asks for something new about a table. */
export const askForMore = createServerFn({ method: 'POST' })
  .validator(writtenSchema.extend({ asset_id: z.string().min(1) }))
  .handler(({ data: { env, key, ...body } }) =>
    phloApi(`api/v1/issues?${query({ env })}`, issueSchema, {
      env,
      method: 'POST',
      idempotencyKey: key,
      body,
      timeoutMs,
    }),
  )
