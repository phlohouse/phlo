/** The stacks a project can be on, what moving to each means, and the moves so far. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { forAdmins, inEnv, lookSchema } from './host'

const stackSchema = z.object({
  name: z.string(),
  who: z.string(),
  tables: z.string(),
  files: z.string(),
  answers: z.string(),
  branches: z.boolean(),
  containers: z.boolean(),
  // Whether this computer can run containers now. Null for a stack without any.
  containers_run: z.boolean().nullable(),
  // Why phlo cannot move this project there.
  refuses: z.string().nullable(),
  problems: z.array(z.string()),
  to_look_at: z.array(z.string()),
  // It was here before, and a move there replaces the tables it left.
  has_old_tables: z.boolean(),
})
export type Stack = z.infer<typeof stackSchema>

const moveSchema = z.object({
  id: z.string(),
  source: z.string(),
  target: z.string(),
  state: z.enum(['started', 'copied', 'completed', 'failed', 'undone']),
  started_at: z.string(),
  finished_at: z.string().nullable(),
  // Why it failed.
  error: z.string().nullable(),
  tables: z.number(),
  rows: z.number(),
  views_not_made: z.array(z.string()),
  can_undo: z.boolean(),
})
export type StackMove = z.infer<typeof moveSchema>

const movesSchema = lookSchema(
  z.object({
    stack: z.string().nullable(),
    not_possible: z.string().nullable(),
    stacks: z.array(stackSchema),
    moves: z.array(moveSchema),
  }),
)
type MovesLook = z.infer<typeof movesSchema>
export type Moves = NonNullable<MovesLook['result']>

/** Null for someone who may not see them. */
export const getMoves = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/host-looks/moves.look', movesSchema, { env })),
  )
