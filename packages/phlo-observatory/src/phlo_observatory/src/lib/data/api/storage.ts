/** What takes up space in a lakehouse: its tables, and the rest of the disk. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { forAdmins, healthMarkSchema, inEnv, lookSchema } from './host'

const tableSchema = z.object({
  table: z.string(),
  bytes: z.number(),
  files: z.number(),
  // Null when the place where tables are kept cannot say.
  old_bytes: z.number().nullable(),
  old_files: z.number().nullable(),
  // The most that goes when versions older than `keep_days` are deleted.
  freeable_bytes: z.number().nullable(),
  notes_bytes: z.number().nullable(),
  small_files: z.boolean(),
})
export type TableSize = z.infer<typeof tableSchema>

const placeSchema = z.object({
  id: z.string(),
  kind: z.enum([
    'service',
    'backups',
    'upgrades',
    'history',
    'other',
    'leftover',
    'computer',
  ]),
  title: z.string(),
  bytes: z.number(),
  parts: z.array(z.object({ name: z.string(), bytes: z.number() })),
  unused_bytes: z.number().nullable(),
  // Deletes it, or the unused part of it.
  command: z.string().nullable(),
})
export type Place = z.infer<typeof placeSchema>

const catalogueServiceSchema = z.object({
  name: z.string(),
  title: z.string(),
  token_help: z.string(),
  token_url: z.string().nullable(),
  // What keeping the catalogue there makes different, and what it leaves alone.
  changes: z.array(z.string()),
  stays: z.array(z.string()),
})
export type CatalogueService = z.infer<typeof catalogueServiceSchema>

const storageSchema = z.object({
  disk: z.object({
    total_bytes: z.number(),
    free_bytes: z.number(),
    mark: healthMarkSchema,
  }),
  places: z.array(placeSchema),
  problems: z.array(z.string()),
  // Where the files of the tables are, or null when they cannot move.
  home: z
    .object({ place: z.string(), url: z.string(), in_project: z.boolean() })
    .nullable(),
  // Where the lakehouse's catalogue is when a service keeps it, or null when no service can.
  catalogue: z
    .object({
      service: z.string().nullable(),
      database: z.string().nullable(),
      // Those that could keep it, as the table store says.
      services: z.array(catalogueServiceSchema),
    })
    .nullable(),
  // Why there are no tables to show, or the tables.
  lake: z.union([
    z.object({
      problem: z.null(),
      keep_days: z.number(),
      tables: z.array(tableSchema),
      loose_bytes: z.number().nullable(),
      loose_files: z.number().nullable(),
      // Deleting the old versions of one table deletes those of all.
      one_history: z.boolean(),
      problems: z.array(z.string()),
    }),
    z.object({ problem: z.string() }),
  ]),
})
export type Storage = z.infer<typeof storageSchema>

const lookedAt = lookSchema(storageSchema)
export type StorageLook = z.infer<typeof lookedAt>

/** Null for someone who may not see it. */
export const getStorage = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/host-looks/storage.look', lookedAt, { env })),
  )
