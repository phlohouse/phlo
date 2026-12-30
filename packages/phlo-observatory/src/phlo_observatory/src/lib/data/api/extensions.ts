/**
 * Generic Observatory extension manifest and packaged asset loader.
 */
import { createServerFn, createServerOnlyFn } from '@tanstack/react-start'
import { z } from 'zod'
import { PhloApiError, phloApi } from './client'

export const extensionNavItemSchema = z.object({
  title: z.string(),
  to: z.string(),
  area: z.enum(['data', 'build', 'runs', 'lakehouse']).default('data'),
})

export const extensionRouteSchema = z.object({
  path: z.string(),
  module: z.string(),
  export: z.string().optional(),
  whole_page: z.boolean().default(false),
  title: z.string().nullish(),
  /** The page of the menu that it belongs to, when it is not in the menu itself. */
  under: z.string().nullish(),
})

const extensionTabSchema = z.object({
  /** The tab in the address. */
  name: z.string(),
  title: z.string(),
  button: z.object({ title: z.string(), to: z.string() }).nullish(),
})

export const extensionSlotSchema = z.object({
  slot_id: z.string(),
  module: z.string(),
  export: z.string().optional(),
  tab: extensionTabSchema.nullish(),
})

export const extensionSettingsPanelSchema = z.object({
  module: z.string(),
  export: z.string().optional(),
})

export const extensionManifestViewSchema = z.object({
  name: z.string(),
  assets_base_path: z.string(),
  /** An administrator can switch off its pages. */
  enabled: z.boolean(),
  manifest: z.object({
    name: z.string(),
    version: z.string(),
    ui: z
      .object({
        routes: z.array(extensionRouteSchema).optional(),
        nav: z.array(extensionNavItemSchema).optional(),
        slots: z.array(extensionSlotSchema).optional(),
        settings: z.array(extensionSettingsPanelSchema).optional(),
        /** What its code may ask the API for. */
        api: z.array(z.string()).optional(),
      })
      .optional(),
  }),
})

export const extensionListSchema = z.object({
  scope: z.literal('project'),
  items: z.array(extensionManifestViewSchema),
})

export type InstalledExtension = z.infer<typeof extensionManifestViewSchema>
export type ExtensionTab = z.infer<typeof extensionTabSchema>
export type AddedPage = z.infer<typeof extensionRouteSchema>

export const getInstalledExtensions = createServerFn({ method: 'GET' }).handler(
  () => phloApi('/api/v1/extensions', extensionListSchema),
)

export const getExtensionAssetSource = createServerFn({ method: 'GET' })
  .validator(
    z.object({
      name: z.string().min(1),
      assetPath: z.string().min(1),
    }),
  )
  .handler(({ data }) =>
    phloApi(
      `/api/v1/extensions/${encodeURIComponent(data.name)}/assets/${data.assetPath.replace(/^\/+/, '')}`,
      z.string(),
      { responseType: 'text' },
    ),
  )

/** What follows /api/v1/ in an address, if an installed package says that its pages ask for it. */
export const pathOfPackages = createServerOnlyFn(async (path: string) => {
  // This also takes out `..`, so what is compared is what is asked.
  const { pathname, search } = new URL(path, 'http://api.invalid')
  const { items } = await phloApi('/api/v1/extensions', extensionListSchema)
  const declared = items
    .filter(({ enabled }) => enabled)
    .flatMap(({ manifest }) => manifest.ui?.api ?? [])
  return declared.some(
    (known) => pathname === known || pathname.startsWith(`${known}/`),
  )
    ? pathname.slice('/api/v1/'.length) + search
    : null
})

/** What was refused is something to put right on the page. Other errors are thrown. */
const refusals = [400, 403, 404, 409, 422, 503]

/** Some answers take the API a while, such as one that waits until new tables are known. */
const patience = 120_000

export const proxyExtensionApi = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      path: z.string(),
      method: z.enum(['GET', 'POST', 'PUT', 'PATCH', 'DELETE']).default('GET'),
      body: z.string().optional(),
    }),
  )
  .handler(async ({ data: { path: asked, method, body } }) => {
    const path = await pathOfPackages(asked)
    if (path === null)
      throw new Error(`No installed package says that it uses ${asked}.`)
    try {
      const answer = await phloApi(`/api/v1/${path}`, z.unknown(), {
        method,
        body: body === undefined ? undefined : (JSON.parse(body) as unknown),
        timeoutMs: patience,
      })
      return { ok: true, status: 200, text: JSON.stringify(answer ?? null) }
    } catch (error) {
      if (error instanceof PhloApiError && refusals.includes(error.status))
        return {
          ok: false,
          status: error.status,
          text: error.detail ?? error.message,
        }
      throw error
    }
  })
