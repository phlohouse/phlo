/** Whether this person can open a terminal on the lakehouse's computer, and which are open. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { aboutThePage, phloApi } from './client'
import { forAdmins } from './host'

const terminalsSchema = z.object({
  on: z.boolean(),
  helper_running: z.boolean(),
  /** Whether the API is on that computer itself, and not in a container. */
  can_start_helper: z.boolean(),
  /** Without sign-in, whoever reaches Observatory gets the shell. */
  signed_in: z.boolean(),
  /** Why this page may not turn them on or show a password. Null where it may. */
  not_from_here: z.string().nullable(),
  items: z.array(z.object({ id: z.string(), opened_at: z.string() })),
})
export type Terminals = z.infer<typeof terminalsSchema>

/** Null for someone who may not have one. */
export const getTerminals = createServerFn({ method: 'GET' }).handler(() =>
  forAdmins(
    phloApi('api/v1/host-terminals', terminalsSchema, {
      headers: aboutThePage(),
    }),
  ),
)
