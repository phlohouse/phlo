/**
 * Generic Observatory extension manifest and packaged asset loader.
 */
import { createServerFn } from '@tanstack/react-start'
import { z } from 'zod'
import { phloApi } from './client'

export const extensionNavItemSchema = z.object({
  title: z.string(),
  to: z.string(),
})

export const extensionRouteSchema = z.object({
  path: z.string(),
  module: z.string(),
  export: z.string().optional(),
})

export const extensionManifestViewSchema = z.object({
  name: z.string(),
  assets_base_path: z.string(),
  manifest: z.object({
    name: z.string(),
    version: z.string(),
    ui: z
      .object({
        routes: z.array(extensionRouteSchema).optional(),
        nav: z.array(extensionNavItemSchema).optional(),
      })
      .optional(),
  }),
})

export const extensionListSchema = z.object({
  scope: z.literal('project'),
  items: z.array(extensionManifestViewSchema),
})

export type InstalledExtension = z.infer<typeof extensionManifestViewSchema>

export const getInstalledExtensions = createServerFn({ method: 'GET' }).handler(
  () => phloApi('/api/v1/extensions', extensionListSchema),
)

export const getExtensionAssetSource = createServerFn({ method: 'GET' })
  .inputValidator(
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
