/**
 * Generic Observatory extension manifest and packaged asset loader.
 */
import { createServerFn } from '@tanstack/react-start'
import { getRequestHeader } from '@tanstack/react-start/server'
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

export const proxyExtensionApi = createServerFn({ method: 'POST' })
  .inputValidator(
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
    const baseUrl = process.env.PHLO_API_URL
    if (!baseUrl) {
      throw new Error('Phlo API is not configured (set PHLO_API_URL).')
    }
    const headers = new Headers({ accept: 'application/json' })
    const authorization = getRequestHeader('authorization')
    const accessToken = getRequestHeader('x-auth-request-access-token')
    const bearer = authorization?.startsWith('Bearer ')
      ? authorization
      : accessToken
        ? `Bearer ${accessToken}`
        : undefined
    if (bearer) headers.set('authorization', bearer)
    if (data.body !== undefined) {
      headers.set('content-type', 'application/json')
    }
    const resp = await fetch(
      new URL(data.path, `${baseUrl.replace(/\/$/, '')}/`),
      {
        method: data.method,
        headers,
        body: data.body,
        cache: 'no-store',
        signal: AbortSignal.timeout(10_000),
      },
    )
    const text = await resp.text()
    return { status: resp.status, ok: resp.ok, text }
  })
