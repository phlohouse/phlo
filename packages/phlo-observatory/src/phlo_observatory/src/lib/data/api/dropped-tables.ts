/** Lists the tables that somebody dropped, and brings one back. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { environmentSchema, phloApi, query } from './client'

const droppedTableSchema = z.object({
  table: z.string(),
  /** Tells this drop from another one of the same name. */
  drop_id: z.string(),
  dropped_at: z.string(),
  dropped_by: z.string().nullable(),
  /** When it is deleted for good, where the lakehouse knows. */
  kept_until: z.string().nullable(),
  /** There is a table of that name again, so this one needs another. */
  name_taken: z.boolean(),
  may_restore: z.boolean(),
})
export type DroppedTable = z.infer<typeof droppedTableSchema>

const droppedTablesSchema = z.object({
  env: environmentSchema,
  /** Why this lakehouse cannot bring tables back. */
  unavailable: z.string().nullable(),
  days: z.number(),
  items: z.array(droppedTableSchema),
})
export type DroppedTables = z.infer<typeof droppedTablesSchema>

export const getDroppedTables = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      env: environmentSchema,
      days: z.number().int().min(1).max(3650),
    }),
  )
  .handler(({ data: { env, days } }) =>
    phloApi(
      `api/v1/dropped-tables?${query({ env, days })}`,
      droppedTablesSchema,
      { env },
    ),
  )

export const restoreDroppedTable = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      env: environmentSchema,
      table: z.string().min(1).max(512),
      drop_id: z.string().min(1).max(128),
      as_name: z.string().trim().max(257).optional(),
    }),
  )
  .handler(({ data: { env, ...body } }) =>
    phloApi(
      `api/v1/dropped-tables/restore?${query({ env })}`,
      z.object({ env: environmentSchema, table: z.string() }),
      { env, body, method: 'POST' },
    ),
  )
