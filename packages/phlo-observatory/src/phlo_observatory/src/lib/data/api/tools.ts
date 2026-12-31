/** The tools a lakehouse can have, and what adding or removing one would change. */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'
import { fileChangeSchema, forAdmins, inEnv, lookSchema } from './host'

const toolSchema = z.object({
  name: z.string(),
  service: z.string(),
  title: z.string(),
  does: z.string(),
  group: z.enum(['look', 'bring_in', 'find', 'share', 'run']),
  // What someone sees once it is in, also when that is nothing.
  shows: z.string().nullable(),
  // What someone has to do before it is of use, and the one command that does it.
  first: z.string().nullable(),
  first_command: z.string().nullable(),
  keeps: z.string().nullable(),
  added: z.boolean(),
  running: z.boolean(),
  // It starts and stops again, or says it is not healthy.
  failing: z.boolean(),
  installed: z.boolean(),
  // It runs in a container beside services that run without any.
  in_container: z.boolean(),
  // Why it is no use in this lakehouse, if it is not.
  no_use: z.string().nullable(),
  // The stacks to move to for one that is no use here.
  works_on: z.array(z.string()),
  support: z.string().nullable(),
  port: z.number().nullable(),
  // It has a web page of its own, also while it has no port yet.
  web_page: z.boolean(),
  page: z.string().nullable(),
  // Nothing runs for it: the project gets its package, whose work the pipelines do.
  only_package: z.boolean(),
  // Another package brought it, so it cannot be taken out by itself.
  comes_along: z.boolean(),
  // The address of the page that says how to use it.
  guide: z.string().nullable(),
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
  removes_packages: z.array(z.string()),
  // Packages that the project has in another version, as "name 1.0 to 2.0".
  moves_packages: z.array(z.string()),
  passwords: z.array(z.string()),
  needs: z.array(
    z.object({
      service: z.string(),
      setting: z.string(),
      description: z.string(),
    }),
  ),
  taken_ports: z.array(z.object({ service: z.string(), port: z.number() })),
  // Why this computer cannot run a container now, when the change needs one.
  no_containers: z.string().nullable(),
  settings: z.array(fileChangeSchema),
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

/** What installing Python packages would change, tools of phlo or not. */
export const getPackagesChange = createServerFn({ method: 'GET' })
  .validator(
    inEnv.extend({ packages: z.array(z.string().max(256)).min(1).max(20) }),
  )
  .handler(({ data: { env, packages } }) =>
    forAdmins(
      phloApi(
        `api/v1/host-looks/packages.add.look?${packages
          .map((name) => `packages=${encodeURIComponent(name)}`)
          .join('&')}`,
        changeLookSchema,
        { env },
      ),
    ),
  )
