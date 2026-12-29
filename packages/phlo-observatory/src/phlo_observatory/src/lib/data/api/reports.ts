/** Reads, draws and saves reports: pages built from the lakehouse, each with its own readers. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import {
  PhloApiError,
  environmentSchema,
  orNotFound,
  phloApi,
  query,
} from './client'

const peopleSchema = z.object({
  users: z.array(z.string()),
  roles: z.array(z.string()),
  everyone: z.boolean(),
})
const settingsSchema = z.object({
  readers: peopleSchema,
  editors: peopleSchema,
  cron: z.string().nullable(),
  deliver_to: z.array(z.string()),
  pdf: z.boolean(),
})
const summarySchema = z.object({
  name: z.string(),
  title: z.string(),
  domain: z.string().nullish(),
  author: z.string().nullable(),
  built_at: z.string().nullable(),
  tables: z.array(z.string()),
  can_edit: z.boolean(),
  can_manage: z.boolean(),
  problem: z.string().nullable(),
})
const listSchema = z.object({
  env: environmentSchema,
  unavailable: z.string().nullable(),
  can_write: z.boolean(),
  items: z.array(summarySchema),
})
const buildSchema = z.object({
  id: z.string(),
  run_id: z.string(),
  built_at: z.string(),
  built_as: z.string().nullable(),
  current: z.boolean(),
  pdf: z.boolean(),
})
const parametersSchema = z.record(z.string(), z.json())
const reportSchema = z.object({
  env: environmentSchema,
  summary: summarySchema,
  asset: z.string(),
  waiting_for_build: z.boolean(),
  warnings: z.array(z.string()),
  parameters: parametersSchema,
  builds: z.array(buildSchema),
  text: z.string().nullable(),
  digest: z.string().nullable(),
  settings: settingsSchema.nullable(),
  saved_by: z.string().nullable(),
  changed_elsewhere: z.boolean(),
})
const drawnSchema = z.object({
  html: z.string(),
  warnings: z.array(z.string()),
  parameters: parametersSchema,
})
const choicesSchema = z.object({
  users: z.array(z.string()),
  roles: z.array(z.string()),
  destinations: z.array(z.string()),
})

export type ReportPeople = z.infer<typeof peopleSchema>
export type ReportSettings = z.infer<typeof settingsSchema>
export type ReportSummary = z.infer<typeof summarySchema>
export type ReportList = z.infer<typeof listSchema>
export type Report = z.infer<typeof reportSchema>
export type ReportChoices = z.infer<typeof choicesSchema>
export type ReportValues = z.infer<typeof parametersSchema>

const inEnv = z.object({ env: environmentSchema })
const ofReport = inEnv.extend({ name: z.string().min(1).max(64) })
const text = z.string().max(1_000_000)

/** What was refused is something to put right on the page. Other errors are thrown. */
export type Answer<T> =
  { state: 'ok'; data: T } | { state: 'refused'; message: string }

async function answered<T>(request: Promise<T>): Promise<Answer<T>> {
  try {
    return { state: 'ok', data: await request }
  } catch (error) {
    if (
      error instanceof PhloApiError &&
      [400, 403, 404, 409, 422, 503].includes(error.status)
    )
      return { state: 'refused', message: error.detail ?? error.message }
    throw error
  }
}

export const getReports = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/reports?${query({ env })}`, listSchema, { env }),
  )

export const getReport = createServerFn({ method: 'GET' })
  .validator(ofReport)
  .handler(({ data: { env, name } }) =>
    orNotFound(
      phloApi(
        `api/v1/reports/${encodeURIComponent(name)}?${query({ env })}`,
        reportSchema,
        { env },
      ),
    ),
  )

/** The page of one build, to show where it can do nothing else. */
export const getReportPage = createServerFn({ method: 'GET' })
  .validator(ofReport.extend({ build: z.string().min(1) }))
  .handler(async ({ data: { env, name, build } }) => {
    const page = await phloApi(
      `api/v1/reports/${encodeURIComponent(name)}/page?${query({ env, build })}`,
      z.object({ html: z.string() }),
      { timeoutMs: 60_000 },
    )
    return page.html
  })

/** Draws what is on the screen, with the access of whoever asks. Saves nothing. */
export const drawReport = createServerFn({ method: 'POST' })
  .validator(inEnv.extend({ text, values: parametersSchema }))
  .handler(({ data: { env, ...body } }) =>
    answered(
      phloApi(`api/v1/reports/preview?${query({ env })}`, drawnSchema, {
        method: 'POST',
        body,
        // It runs every query of the report.
        timeoutMs: 180_000,
      }),
    ),
  )

export const saveReport = createServerFn({ method: 'POST' })
  .validator(
    ofReport.extend({
      text,
      settings: settingsSchema,
      /** The one that was opened, or null for a new report. */
      digest: z.string().nullable(),
    }),
  )
  .handler(({ data: { env, name, digest, ...body } }) =>
    answered(
      phloApi(
        `api/v1/reports/${encodeURIComponent(name)}?${query({ env })}`,
        reportSchema,
        {
          env,
          method: 'PUT',
          body: { ...body, expected_digest: digest },
          timeoutMs: 60_000,
        },
      ),
    ),
  )

export const deleteReport = createServerFn({ method: 'POST' })
  .validator(ofReport.extend({ digest: z.string().min(1) }))
  .handler(({ data: { env, name, digest } }) =>
    answered(
      phloApi(
        `api/v1/reports/${encodeURIComponent(name)}?${query({ env, digest })}`,
        z.string(),
        {
          method: 'DELETE',
          responseType: 'text',
          timeoutMs: 60_000,
        },
      ),
    ),
  )

export const buildReport = createServerFn({ method: 'POST' })
  .validator(ofReport)
  .handler(({ data: { env, name } }) =>
    answered(
      phloApi(
        `api/v1/reports/${encodeURIComponent(name)}/build?${query({ env })}`,
        z.object({
          state: z.enum(['started', 'getting_ready']),
          run_id: z.string().nullable(),
        }),
        { method: 'POST', timeoutMs: 60_000 },
      ),
    ),
  )

/** The text of a new report about the rows of one query. */
export const startReport = createServerFn({ method: 'POST' })
  .validator(
    inEnv.extend({
      title: z.string().min(1).max(200),
      sql: z.string().min(1).max(100_000),
    }),
  )
  .handler(async ({ data: { env, ...body } }) => {
    const started = await phloApi(
      `api/v1/reports/starter?${query({ env })}`,
      z.object({ text: z.string() }),
      { method: 'POST', body },
    )
    return started.text
  })

/** How a report is written, in Markdown. */
export const getReportGuide = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(async ({ data: { env } }) => {
    const format = await phloApi(
      `api/v1/reports/format?${query({ env })}`,
      z.object({ guide: z.string() }),
    )
    return format.guide
  })

/** Names to share a report with, and the places it can be sent to. */
export const getReportChoices = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    phloApi(`api/v1/reports/people?${query({ env })}`, choicesSchema),
  )
