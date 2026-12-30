/** Excel workbooks that share a layout: what is in one, and the folder that phlo loads. */
import { apiFile, askApi, base64, given, query } from '@phlo/observatory'
import { z } from 'zod'
import type { FileKind } from '@phlo/observatory'

export const excel: FileKind = {
  label: 'An Excel workbook from your computer',
  accept:
    '.xlsx,.xlsm,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  ends: /\.xls[xm]$/i,
  most: 10 * 1024 * 1024,
  other: 'Choose an .xlsx or .xlsm workbook. Excel saves an older one as that.',
  big: 'That workbook is bigger than 10 MB.',
}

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
  columns: z.array(z.object({ name: z.string(), type: z.string() })),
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
  env: z.string(),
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

type Layout = { env: string; name: string }
type InFolder = Layout & { file: string }

const sent = async (file: File) => ({
  filename: file.name,
  content: await base64(file),
})

export const getWorkbookLayouts = (env: string) =>
  given(
    askApi(
      `workbooks?${query({ env })}`,
      z.object({ items: z.array(layoutNameSchema) }),
    ),
  )

export const getWorkbookLayout = ({ env, name }: Layout) =>
  askApi(`workbooks/${name}?${query({ env })}`, layoutSchema)

/** Read a workbook and draw it. Nothing is kept. */
export const lookAtWorkbook = async ({
  env,
  file,
  layout,
  text,
}: {
  env: string
  file: File
  /** The layout to read it with. Without one, whichever fits. */
  layout?: string
  /** What a layout says while someone writes it. */
  text?: string
}) =>
  askApi(`workbooks/look?${query({ env })}`, lookSchema, {
    method: 'POST',
    body: {
      ...(await sent(file)),
      layout,
      text,
      // The editor shows the workbook itself.
      pictures: text === undefined,
    },
  })

export const getWorkbook = ({ env, name, file }: InFolder) =>
  askApi(
    `workbooks/${name}/files/${encodeURIComponent(file)}?${query({ env })}`,
    lookSchema,
  )

/** Where the browser gets the workbook as it is in its folder. */
export const workbookFile = ({ env, name, file }: InFolder) =>
  apiFile(
    `workbooks/${name}/files/${encodeURIComponent(file)}/content?${query({ env })}`,
  )

export const createWorkbookLayout = async ({
  env,
  name,
  text,
  file,
}: Layout & { text: string; file: File }) =>
  askApi(`workbooks/${name}?${query({ env })}`, layoutSchema, {
    method: 'POST',
    body: { text, workbook: await sent(file) },
  })

export const saveWorkbookLayout = ({
  env,
  name,
  text,
}: Layout & { text: string }) =>
  askApi(`workbooks/${name}?${query({ env })}`, layoutSchema, {
    method: 'PUT',
    body: { text },
  })

export const addWorkbook = async ({
  env,
  name,
  file,
  replace,
}: Layout & { file: File; replace: boolean }) =>
  askApi(`workbooks/${name}/files?${query({ env, replace })}`, layoutSchema, {
    method: 'POST',
    body: await sent(file),
  })

export const setWorkbookAside = ({ env, name, file }: InFolder) =>
  askApi(
    `workbooks/${name}/files/${encodeURIComponent(file)}/set-aside?${query({ env })}`,
    layoutSchema,
    { method: 'POST' },
  )

/** Loads go on without these until they are corrected. */
export const leaveWorkbooksOut = ({
  env,
  name,
  files,
}: Layout & { files: Array<string> }) =>
  askApi(`workbooks/${name}/leave-out?${query({ env })}`, layoutSchema, {
    method: 'POST',
    body: { files },
  })

export const loadWorkbooks = ({ env, name }: Layout) =>
  given(
    askApi(
      `workbooks/${name}/load?${query({ env })}`,
      z.object({
        state: z.enum(['getting_ready', 'started']),
        run_id: z.string().nullable(),
      }),
      { method: 'POST' },
    ),
  )

export const takeWorkbooksBack = ({ env, name }: Layout) =>
  askApi(
    `workbooks/${name}?${query({ env })}`,
    z.object({
      name: z.string(),
      tables_removed: z.array(z.string()),
      files_kept: z.array(z.string()),
    }),
    { method: 'DELETE' },
  )
