/**
 * Generic Observatory extension manifest and packaged asset loader.
 */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'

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
})

export const extensionSlotSchema = z.object({
  slot_id: z.string(),
  module: z.string(),
  export: z.string().optional(),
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
      })
      .optional(),
  }),
})

export const extensionListSchema = z.object({
  scope: z.literal('project'),
  items: z.array(extensionManifestViewSchema),
})

export type InstalledExtension = z.infer<typeof extensionManifestViewSchema>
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

export const proxyExtensionApi = createServerFn({ method: 'POST' })
  .validator(
    z.object({
      path: z
        .string()
        .refine(
          (p) => p.startsWith('/api/v1/'),
          'Extension API calls must target /api/v1/',
        ),
      method: z.enum(['GET', 'POST', 'PATCH', 'DELETE']).default('GET'),
      body: z.string().optional(),
    }),
  )
  .handler(async ({ data }) => {
    const parsedBody =
      data.body !== undefined ? (JSON.parse(data.body) as unknown) : undefined
    const subpath = data.path.replace(/^\/api\/v1\/catalog\//, '')
    if (!data.path.startsWith('/api/v1/catalog/')) {
      throw new Error(
        'Extension API proxy only supports /api/v1/catalog/ paths.',
      )
    }
    const payload =
      data.method === 'POST'
        ? await phloApi(`/api/v1/catalog/${subpath}`, z.unknown(), {
            method: 'POST',
            body: parsedBody,
          })
        : data.method === 'PATCH'
          ? await phloApi(`/api/v1/catalog/${subpath}`, z.unknown(), {
              method: 'PATCH',
              body: parsedBody,
            })
          : data.method === 'DELETE'
            ? await phloApi(`/api/v1/catalog/${subpath}`, z.unknown(), {
                method: 'DELETE',
              })
            : await phloApi(`/api/v1/catalog/${subpath}`, z.unknown(), {
                method: 'GET',
              })
    return {
      status: 200,
      ok: true,
      text:
        payload === undefined || payload === null
          ? ''
          : JSON.stringify(payload),
    }
  })
