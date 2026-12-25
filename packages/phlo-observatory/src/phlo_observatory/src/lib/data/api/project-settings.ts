/** The settings in the project's phlo.yaml, and what changing them does to the lakehouse. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { fileChangeSchema, forAdmins, inEnv, lookSchema } from './host'

export const groups = [
  'assistant',
  'runs',
  'tables',
  'changes',
  'alerts',
  'ask',
  'machine',
  'security',
  'pages',
] as const
export type SettingGroup = (typeof groups)[number]

const settingSchema = z.object({
  name: z.string(),
  title: z.string(),
  does: z.string(),
  group: z.enum(groups),
  value: z.json(),
  default: z.json(),
  choices: z.array(z.object({ value: z.json(), label: z.string() })),
  // Another setting that has to be on first, by its place in phlo.yaml.
  needs: z.string().nullable(),
  ready: z.boolean(),
  // It means something only while another setting has one of these values.
  only_when: z
    .object({ name: z.string(), values: z.array(z.json()) })
    .nullable(),
  // What turns it on at the lakehouse's computer, where no page may.
  command: z.string().nullable(),
})
export type ProjectSetting = z.infer<typeof settingSchema>

const changeSchema = z.object({
  restarts: z.array(z.string()),
  starts: z.array(z.string()),
  stops: z.array(z.string()),
  files: z.array(fileChangeSchema),
})
export type SettingsChange = z.infer<typeof changeSchema>

const lookedAt = lookSchema(
  z.object({
    settings: z.array(settingSchema),
    // Without them there is one live copy of the tables, and nothing to merge.
    branches: z.boolean(),
    // Whether anything acts on the settings for late tables and tidying.
    looks_after_tables: z.boolean().default(false),
  }),
)
const changeLookedAt = lookSchema(changeSchema)

/** Null for someone who may not see them. */
export const getProjectSettings = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/host-looks/settings.look', lookedAt, { env })),
  )

/** What these new settings would restart. Each reads NAME=VALUE. */
export const getSettingsChange = createServerFn({ method: 'GET' })
  .validator(inEnv.extend({ changes: z.array(z.string()).min(1).max(100) }))
  .handler(({ data: { env, changes } }) => {
    const query = new URLSearchParams(changes.map((one) => ['changes', one]))
    return phloApi(
      `api/v1/host-looks/settings.set.look?${query}`,
      changeLookedAt,
      { env },
    )
  })
