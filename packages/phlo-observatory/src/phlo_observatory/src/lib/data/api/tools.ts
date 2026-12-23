/** The tools a lakehouse can have, and what adding or removing one would change. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { forAdmins, inEnv, lookSchema } from './host'

const toolSchema = z.object({
  name: z.string(),
  service: z.string(),
  title: z.string(),
  does: z.string(),
  group: z.enum(['look', 'bring_in', 'find', 'share', 'run']),
  keeps: z.string().nullable(),
  added: z.boolean(),
  running: z.boolean(),
  // It starts and stops again, or says it is not healthy.
  failing: z.boolean(),
  installed: z.boolean(),
  needs_containers: z.boolean(),
  support: z.string().nullable(),
  port: z.number().nullable(),
  page: z.string().nullable(),
})
export type Tool = z.infer<typeof toolSchema>

const partsSchema = z.array(
  z.object({ name: z.string(), description: z.string() }),
)

const changeSchema = z.object({
  starts: partsSchema,
  stops: partsSchema,
  restarts: partsSchema,
  packages: z.array(z.string()),
  passwords: z.array(z.string()),
  needs: z.array(
    z.object({
      service: z.string(),
      setting: z.string(),
      description: z.string(),
    }),
  ),
  taken_ports: z.array(z.object({ service: z.string(), port: z.number() })),
  settings: z.object({ before: z.string(), after: z.string() }).nullable(),
  // False when a package has to be in the project before the rest can be known.
  complete: z.boolean(),
})
export type ToolChange = z.infer<typeof changeSchema>

const toolsSchema = lookSchema(z.object({ tools: z.array(toolSchema) }))
export type ToolsLook = z.infer<typeof toolsSchema>

const changeLookSchema = lookSchema(changeSchema)
export type ToolChangeLook = z.infer<typeof changeLookSchema>

/** Null for someone who may not see them. */
export const getTools = createServerFn({ method: 'GET' })
  .validator(inEnv)
  .handler(({ data: { env } }) =>
    forAdmins(phloApi('api/v1/host-looks/tools.look', toolsSchema, { env })),
  )

export const getToolChange = createServerFn({ method: 'GET' })
  .validator(
    inEnv.extend({
      name: z.string().max(128),
      way: z.enum(['add', 'remove']),
    }),
  )
  .handler(({ data: { env, name, way } }) =>
    forAdmins(
      phloApi(
        `api/v1/host-looks/tools.${way}.look?name=${encodeURIComponent(name)}`,
        changeLookSchema,
        { env },
      ),
    ),
  )
