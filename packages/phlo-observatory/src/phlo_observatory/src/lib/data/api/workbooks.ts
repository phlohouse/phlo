/** Excel workbooks that share a layout: what is in one, and the folder that phlo loads. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import {
  PhloApiError,
  environmentSchema,
  orNotFound,
  phloApi,
  query,
} from './client'

export const MAX_WORKBOOK_BYTES = 10 * 1024 * 1024

const problemSchema = z.object({
  field: z.string(),
  ref: z.string().nullable(),
  message: z.string(),
})
const sheetSchema = z.object({
  name: z.string(),
  picture: z.string().startsWith('data:image/png;base64,'),
  width: z.number(),
  height: z.number(),
  cut: z.boolean(),
  ranges: z.array(
    z.object({
      label: z.string(),
      ref: z.string(),
      problem: z.string().nullable(),
      left: z.number(),
      top: z.number(),
      right: z.number(),
      bottom: z.number(),
    }),
  ),
})
const rowsSchema = z.object({
  table: z.string(),
  columns: z.array(
    z.object({
      name: z.string(),
      type: z.string(),
      mark: z.string().nullable(),
      part: z.string().nullable(),
    }),
  ),
  rows: z.array(
    z.array(z.union([z.string(), z.number(), z.boolean(), z.null()])),
  ),
  row_count: z.number(),
})
const lookSchema = z.object({
  filename: z.string(),
  layout: z.string().nullable(),
  version: z.string().nullable(),
  reason: z.string().nullable(),
  problems: z.array(problemSchema),
  tables: z.array(rowsSchema),
  sheets: z.array(sheetSchema),
})
const layoutNameSchema = z.object({
  name: z.string(),
  description: z.string(),
  problem: z.string().nullable(),
  loaded: z.boolean(),
  workbook_count: z.number(),
})
const layoutSchema = layoutNameSchema.extend({
  env: environmentSchema,
  text: z.string(),
  folder: z.string(),
  files: z.array(
    z.object({
      name: z.string(),
      byte_count: z.number(),
      modified_at: z.string(),
      problems: z.array(problemSchema),
      left_out: z.boolean(),
    }),
  ),
  tables: z.array(z.object({ table: z.string(), asset_id: z.string() })),
  written: z.array(z.string()),
})

export type WorkbookProblem = z.infer<typeof problemSchema>
export type WorkbookSheet = z.infer<typeof sheetSchema>
export type WorkbookRows = z.infer<typeof rowsSchema>
export type WorkbookLook = z.infer<typeof lookSchema>
export type WorkbookLayoutName = z.infer<typeof layoutNameSchema>
export type WorkbookLayout = z.infer<typeof layoutSchema>
export type WorkbookFile = WorkbookLayout['files'][number]

const env = environmentSchema
const name = z.string().regex(/^[a-z][a-z0-9_]{0,40}$/)
const text = z.string().min(1).max(500_000)
const ofLayout = z.object({ env, name })
const ofFile = ofLayout.extend({ file: z.string().min(1).max(255) })
// It draws a workbook, or waits until the orchestrator knows new tables.
const slow = 120_000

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

/** A form with a workbook in it, and what else was asked. */
function sent<T extends z.ZodRawShape>(data: unknown, shape: T) {
  if (!(data instanceof FormData)) throw new Error('Choose a workbook.')
  const file = data.get('file')
  if (!(file instanceof File)) throw new Error('Choose a workbook.')
  if (file.size > MAX_WORKBOOK_BYTES)
    throw new Error('Workbooks must be at most 10 MB.')
  const { file: _, ...rest } = Object.fromEntries(data)
  return { file, asked: z.object({ env }).extend(shape).parse(rest) }
}
const asWorkbook = async (file: File) => ({
  filename: file.name,
  content: Buffer.from(await file.arrayBuffer()).toString('base64'),
})

export const getWorkbookLayouts = createServerFn({ method: 'GET' })
  .validator(z.object({ env }))
  .handler(({ data }) =>
    phloApi(
      `api/v1/workbooks?${query(data)}`,
      z.object({ env, items: z.array(layoutNameSchema) }),
      { env: data.env },
    ),
  )

export const getWorkbookLayout = createServerFn({ method: 'GET' })
  .validator(ofLayout)
  .handler(({ data }) =>
    orNotFound(
      phloApi(
        `api/v1/workbooks/${data.name}?${query({ env: data.env })}`,
        layoutSchema,
        {
          env: data.env,
          timeoutMs: slow,
        },
      ),
    ),
  )

/** Read a workbook and draw it. Nothing is kept. */
export const lookAtWorkbook = createServerFn({ method: 'POST' })
  .validator((data: FormData) =>
    sent(data, {
      /** The layout to read it with. Without one, whichever fits. */
      layout: name.optional(),
      /** What a layout says while someone writes it. */
      text: text.optional(),
    }),
  )
  .handler(async ({ data: { file, asked } }) =>
    answered(
      phloApi(
        `api/v1/workbooks/look?${query({ env: asked.env })}`,
        lookSchema,
        {
          method: 'POST',
          body: {
            ...(await asWorkbook(file)),
            layout: asked.layout,
            text: asked.text,
            // The editor shows the workbook itself.
            pictures: asked.text === undefined,
          },
          timeoutMs: slow,
        },
      ),
    ),
  )

export const getWorkbook = createServerFn({ method: 'GET' })
  .validator(ofFile)
  .handler(({ data }) =>
    answered(
      phloApi(
        `api/v1/workbooks/${data.name}/files/${encodeURIComponent(data.file)}?${query({ env: data.env })}`,
        lookSchema,
        { timeoutMs: slow },
      ),
    ),
  )

export const createWorkbookLayout = createServerFn({ method: 'POST' })
  .validator((data: FormData) => sent(data, { name, text }))
  .handler(async ({ data: { file, asked } }) =>
    answered(
      phloApi(
        `api/v1/workbooks/${asked.name}?${query({ env: asked.env })}`,
        layoutSchema,
        {
          env: asked.env,
          method: 'POST',
          body: { text: asked.text, workbook: await asWorkbook(file) },
          timeoutMs: slow,
        },
      ),
    ),
  )

export const saveWorkbookLayout = createServerFn({ method: 'POST' })
  .validator(ofLayout.extend({ text }))
  .handler(({ data }) =>
    answered(
      phloApi(
        `api/v1/workbooks/${data.name}?${query({ env: data.env })}`,
        layoutSchema,
        {
          env: data.env,
          method: 'PUT',
          body: { text: data.text },
          timeoutMs: slow,
        },
      ),
    ),
  )

export const addWorkbook = createServerFn({ method: 'POST' })
  .validator((data: FormData) =>
    sent(data, { name, replace: z.enum(['true', 'false']) }),
  )
  .handler(async ({ data: { file, asked } }) =>
    answered(
      phloApi(
        `api/v1/workbooks/${asked.name}/files?${query({ env: asked.env, replace: asked.replace })}`,
        layoutSchema,
        {
          env: asked.env,
          method: 'POST',
          body: await asWorkbook(file),
          timeoutMs: slow,
        },
      ),
    ),
  )

export const setWorkbookAside = createServerFn({ method: 'POST' })
  .validator(ofFile)
  .handler(({ data }) =>
    answered(
      phloApi(
        `api/v1/workbooks/${data.name}/files/${encodeURIComponent(data.file)}/set-aside?${query({ env: data.env })}`,
        layoutSchema,
        { env: data.env, method: 'POST', timeoutMs: slow },
      ),
    ),
  )

/** Loads go on without these until they are corrected. */
export const leaveWorkbooksOut = createServerFn({ method: 'POST' })
  .validator(ofLayout.extend({ files: z.array(z.string()).min(1) }))
  .handler(({ data }) =>
    answered(
      phloApi(
        `api/v1/workbooks/${data.name}/leave-out?${query({ env: data.env })}`,
        layoutSchema,
        {
          env: data.env,
          method: 'POST',
          body: { files: data.files },
          timeoutMs: slow,
        },
      ),
    ),
  )

export const loadWorkbooks = createServerFn({ method: 'POST' })
  .validator(ofLayout)
  .handler(({ data }) =>
    phloApi(
      `api/v1/workbooks/${data.name}/load?${query({ env: data.env })}`,
      z.object({
        state: z.enum(['getting_ready', 'started']),
        run_id: z.string().nullable(),
      }),
      { env: data.env, method: 'POST', timeoutMs: slow },
    ),
  )

export const takeWorkbooksBack = createServerFn({ method: 'POST' })
  .validator(ofLayout)
  .handler(({ data }) =>
    answered(
      phloApi(
        `api/v1/workbooks/${data.name}?${query({ env: data.env })}`,
        z.object({
          name: z.string(),
          tables_removed: z.array(z.string()),
          files_kept: z.array(z.string()),
        }),
        { env: data.env, method: 'DELETE', timeoutMs: slow },
      ),
    ),
  )
