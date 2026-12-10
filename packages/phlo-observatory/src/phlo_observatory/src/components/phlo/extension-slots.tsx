/** Generic fail-open host for Observatory extension UI slots and settings panels. */
import * as React from 'react'
import { getRouteApi } from '@tanstack/react-router'
import type { InstalledExtension } from '@/lib/data/api/extensions'
import {
  getExtensionAssetSource,
  proxyExtensionApi,
} from '@/lib/data/api/extensions'

type LoadedModule = Record<string, unknown>

const moduleCache = new Map<string, Promise<LoadedModule | null>>()

export function ensureExtensionRuntime() {
  const g = globalThis as Record<string, unknown>
  g.__phloReact = React
  if (!g.__phloApiFetch) {
    g.__phloApiFetch = async (
      path: string,
      init?: { method?: 'GET' | 'POST' | 'PATCH' | 'DELETE'; body?: string },
    ) => {
      const resp = await proxyExtensionApi({
        data: {
          path,
          method: init?.method ?? 'GET',
          body: init?.body,
        },
      })
      if (!resp.ok) {
        throw new Error(`HTTP ${resp.status}: ${resp.text}`)
      }
      return resp.text ? JSON.parse(resp.text) : null
    }
  }
}

export function loadBrowserExtensionModule(
  source: string,
): Promise<LoadedModule> {
  return new Promise((resolve, reject) => {
    const id = `__phlo_ext_${crypto.randomUUID().replaceAll('-', '_')}`
    const g = globalThis as Record<string, unknown>
    const blobUrl = URL.createObjectURL(
      new Blob([source], { type: 'text/javascript' }),
    )
    const script = document.createElement('script')
    script.type = 'module'
    const cleanup = () => {
      URL.revokeObjectURL(blobUrl)
      script.remove()
      delete g[id]
    }
    g[id] = (mod: LoadedModule) => {
      cleanup()
      resolve(mod)
    }
    script.textContent = `import * as m from ${JSON.stringify(blobUrl)}; globalThis[${JSON.stringify(id)}]?.(m);`
    script.onerror = () => {
      cleanup()
      reject(new Error('Failed to load extension module script.'))
    }
    document.head.appendChild(script)
  })
}

function loadExtensionModule(
  extensionName: string,
  assetPath: string,
): Promise<LoadedModule | null> {
  const key = `${extensionName}:${assetPath}`
  const existing = moduleCache.get(key)
  if (existing) return existing
  const promise = (async () => {
    try {
      ensureExtensionRuntime()
      const source = await getExtensionAssetSource({
        data: { name: extensionName, assetPath },
      })
      return await loadBrowserExtensionModule(source)
    } catch {
      return null
    }
  })()
  moduleCache.set(key, promise)
  // Forget a failed load so the next mount retries it.
  void promise.then((loaded) => {
    if (loaded === null && moduleCache.get(key) === promise)
      moduleCache.delete(key)
  })
  return promise
}

function MountedExtensionComponent({
  extensionName,
  modulePath,
  exportName,
  componentProps,
}: {
  extensionName: string
  modulePath: string
  exportName: string
  componentProps: Record<string, unknown>
}) {
  const [Component, setComponent] = React.useState<React.ComponentType<
    Record<string, unknown>
  > | null>(null)

  React.useEffect(() => {
    let active = true
    void loadExtensionModule(extensionName, modulePath).then((mod) => {
      if (!active || !mod) return
      const candidate = mod[exportName] ?? mod.default
      if (typeof candidate === 'function') {
        setComponent(
          () => candidate as React.ComponentType<Record<string, unknown>>,
        )
      }
    })
    return () => {
      active = false
    }
  }, [extensionName, modulePath, exportName])

  if (!Component) return null
  return <Component {...componentProps} />
}

/** Renders all enabled extension components registered for a given `slotId`. */
export function ExtensionSlots({
  slotId,
  props = {},
}: {
  slotId: string
  props?: Record<string, unknown>
}) {
  const { extensions, disabledExtensions } =
    getRouteApi('/_app').useLoaderData()
  const matching = extensions
    .filter((ext) => !disabledExtensions.includes(ext.name))
    .flatMap((ext) =>
      (ext.manifest.ui?.slots ?? [])
        .filter((slot) => slot.slot_id === slotId && Boolean(slot.module))
        .map((slot) => ({
          key: `${ext.name}:${slot.slot_id}:${slot.module}:${slot.export ?? 'default'}`,
          extensionName: ext.name,
          modulePath: slot.module,
          exportName: slot.export ?? 'registerSlot',
        })),
    )

  if (!matching.length) return null
  return (
    <>
      {matching.map((item) => (
        <MountedExtensionComponent
          key={item.key}
          extensionName={item.extensionName}
          modulePath={item.modulePath}
          exportName={item.exportName}
          componentProps={props}
        />
      ))}
    </>
  )
}

/** Renders packaged settings panels declared by enabled extensions. */
export function ExtensionSettingsPanels({
  env,
  extensions,
}: {
  env: string
  extensions: Array<InstalledExtension>
}) {
  const panels = extensions.flatMap((ext) =>
    (ext.manifest.ui?.settings ?? [])
      .filter((panel) => Boolean(panel.module))
      .map((panel) => ({
        key: `${ext.name}:${panel.module}:${panel.export ?? 'default'}`,
        extensionName: ext.name,
        modulePath: panel.module,
        exportName: panel.export ?? 'registerSettings',
      })),
  )

  if (!panels.length) return null
  return (
    <>
      {panels.map((item) => (
        <MountedExtensionComponent
          key={item.key}
          extensionName={item.extensionName}
          modulePath={item.modulePath}
          exportName={item.exportName}
          componentProps={{ env }}
        />
      ))}
    </>
  )
}
