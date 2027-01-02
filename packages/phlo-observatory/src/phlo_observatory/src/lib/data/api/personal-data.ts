/** Reads which columns look like personal data, and has phlo look at their values. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { forAdmins, inEnv } from './host'

const columnSchema = z.object({
  table: z.string(),
  column: z.string(),
  type: z.string(),
  kind: z.string(),
  /** The kind in words, such as "email addresses". */
  called: z.string(),
  confidence: z.enum(['likely', 'maybe']),
  why: z.string(),
  looked: z.boolean(),
  /** Whether a rule can name the column. */
  nameable: z.boolean(),
})

const personalDataSchema = z.object({
  env: z.string(),
  columns: z.array(columnSchema),
  not_personal: z.array(z.object({ table: z.string(), column: z.string() })),
  /** Columns that are known to be personal or that a rule hides from someone. */
  known: z.array(
    z.object({
      table: z.string(),
      column: z.string(),
      personal: z.boolean(),
      /** The column that it is made from, or null when someone said it is personal. */
      made_from: z.string().nullable(),
      hidden: z.boolean(),
    }),
  ),
  /** From whom a rule hides all personal data, or null while no rule does. */
  hidden_from: z.string().nullable(),
  /** Tables that are made from personal data in a way that phlo cannot follow. */
  not_followed: z.array(
    z.object({
      table: z.string(),
      why: z.string(),
      reads: z.array(z.string()),
    }),
  ),
  tables: z.number().int().nonnegative(),
  tables_read: z.number().int().nonnegative(),
  unread: z.array(z.string()),
  look: z.object({
    state: z.enum(['never', 'running', 'done', 'failed']),
    done: z.number().int().nonnegative(),
    total: z.number().int().nonnegative(),
    finished_at: z.string().nullable(),
    message: z.string().nullable(),
  }),
  can_hide: z.boolean(),
})
export type PersonalData = z.infer<typeof personalDataSchema>
export type PersonalColumn = PersonalData['columns'][number]
export type KnownColumn = PersonalData['known'][number]

type Env = z.infer<typeof inEnv>['env']

const look = (env: Env, table: string | null) =>
  phloApi(
    `api/v1/admin/personal-data/looks?${new URLSearchParams({ env })}`,
    personalDataSchema,
    // It may have to read a table of a slow engine.
    { env, method: 'POST', body: { table }, timeoutMs: 60_000 },
  )
const known = (env: Env, table?: string) =>
  phloApi(
    `api/v1/admin/personal-data?${new URLSearchParams({ env, ...(table && { table }) })}`,
    personalDataSchema,
    { env },
  )

const ofTable = inEnv.extend({ table: z.string().min(1) })

/** Every table, by what is known now. Null for someone who may not see it. */
export const getPersonalData = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data }) => forAdmins(known(data.env)))

/** One table. Its values are looked at the first time that someone asks. */
export const getPersonalDataOf = createServerFn({ method: 'GET' })
  .validator(ofTable)
  .handler(async ({ data: { env, table } }) => {
    const now = await forAdmins(known(env, table))
    if (!now?.tables || now.tables_read) return now
    // The names still say something when the values cannot be read.
    return look(env, table).catch(() => now)
  })

/** Begins to look at values of every table. */
export const lookForPersonalData = createServerFn({ method: 'POST' })
  .validator(inEnv)
  .handler(({ data }) => look(data.env, null))
