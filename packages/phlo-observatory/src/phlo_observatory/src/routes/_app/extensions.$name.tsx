/**
 * Generic host route for installed Observatory UI extensions (`phlo.plugins.observatory`).
 *
 * Loads the extension's manifest and packaged JavaScript module via phlo-api,
 * exposes `globalThis.__phloReact`, and renders the extension's exported component.
 */
import * as React from 'react'
import { createFileRoute } from '@tanstack/react-router'
import type { InstalledExtension } from '@/lib/data/api/extensions'
import {
  getExtensionAssetSource,
  getInstalledExtensions,
  proxyExtensionApi,
} from '@/lib/data/api/extensions'
import { PageHeader } from '@/components/phlo/page'

type LoaderData =
  | { kind: 'not_found'; name: string }
  | {
      kind: 'loaded'
      extension: InstalledExtension
      moduleSource: string | null
      exportName: string | null
    }

export const Route = createFileRoute('/_app/extensions/$name')({
  loader: async ({ params }): Promise<LoaderData> => {
    const list = await getInstalledExtensions()
    const extension = list.items.find((item) => item.name === params.name)
    if (!extension) {
      return { kind: 'not_found', name: params.name }
    }
    const routeDef = extension.manifest.ui?.routes?.[0]
    if (!routeDef?.module) {
      return {
        kind: 'loaded',
        extension,
        moduleSource: null,
        exportName: null,
      }
    }
    try {
      const moduleSource = await getExtensionAssetSource({
        data: { name: extension.name, assetPath: routeDef.module },
      })
      return {
        kind: 'loaded',
        extension,
        moduleSource,
        exportName: routeDef.export ?? null,
      }
    } catch {
      return {
        kind: 'loaded',
        extension,
        moduleSource: null,
        exportName: routeDef.export ?? null,
      }
    }
  },
  component: ExtensionHostPage,
})

function ExtensionHostPage() {
  const data = Route.useLoaderData()
  const [Component, setComponent] = React.useState<React.ComponentType | null>(
    null,
  )
  const [loadError, setLoadError] = React.useState<string | null>(null)

  React.useEffect(() => {
    if (data.kind !== 'loaded' || !data.moduleSource) {
      setComponent(null)
      return
    }
    let active = true
    ;(globalThis as Record<string, unknown>).__phloReact = React
    ;(globalThis as Record<string, unknown>).__phloApiFetch = async (
      path: string,
      options?: { method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'; body?: string },
    ) => {
      const res = await proxyExtensionApi({
        data: {
          path,
          method: options?.method ?? 'GET',
          body: options?.body,
        },
      })
      if (!res.ok) {
        throw new Error(`Request failed (${res.status})`)
      }
      if (res.status === 204 || !res.text) return null
      return JSON.parse(res.text) as unknown
    }

    const blobUrl = URL.createObjectURL(
      new Blob([data.moduleSource], { type: 'text/javascript' }),
    )
    const id = `__phlo_ext_${crypto.randomUUID().replaceAll('-', '_')}`
    const g = globalThis as Record<string, unknown>
    const script = document.createElement('script')
    script.type = 'module'
    const cleanup = () => {
      URL.revokeObjectURL(blobUrl)
      script.remove()
      delete g[id]
    }
    g[id] = (mod: Record<string, unknown>) => {
      cleanup()
      if (!active) return
      const candidate =
        (data.exportName ? mod[data.exportName] : undefined) ?? mod.default
      if (typeof candidate === 'function') {
        setComponent(() => candidate as React.ComponentType)
      } else {
        setLoadError(
          `Extension module did not export component '${data.exportName ?? 'default'}'.`,
        )
      }
    }
    script.textContent = `import * as m from ${JSON.stringify(blobUrl)}; globalThis[${JSON.stringify(id)}]?.(m);`
    script.onerror = () => {
      cleanup()
      if (!active) return
      setLoadError('Failed to load extension.')
    }
    document.head.appendChild(script)

    return () => {
      active = false
    }
  }, [data])

  if (data.kind === 'not_found') {
    return (
      <>
        <PageHeader title="Extension not found" />
        <div className="p-6 text-sm text-muted-foreground">
          No Observatory extension named{' '}
          <code className="font-mono">{data.name}</code> is installed.
        </div>
      </>
    )
  }

  const title =
    data.extension.manifest.ui?.nav?.[0]?.title ?? data.extension.name

  return (
    <>
      <PageHeader title={title} />
      <div className="min-h-0 flex-1 overflow-y-auto p-4 lg:p-7">
        {loadError ? (
          <p role="alert" className="text-sm text-bad">
            {loadError}
          </p>
        ) : Component ? (
          <Component />
        ) : data.moduleSource ? (
          <p className="text-sm text-muted-foreground">
            Loading {title} extension…
          </p>
        ) : (
          <p className="text-sm text-muted-foreground">
            Extension <code className="font-mono">{data.extension.name}</code>{' '}
            does not expose a packaged UI module.
          </p>
        )}
      </div>
    </>
  )
}
