/** Generic fail-open host for Observatory extension UI slots and settings panels. */
import * as React from 'react'
import {
  getExtensionAssetSource,
  proxyExtensionApi,
} from '@/lib/data/api/extensions'
import { InstalledExtensions } from '@/lib/added-pages'
import type { InstalledExtension } from '@/lib/data/api/extensions'

type LoadedModule = Record<string, unknown>

const moduleCache = new Map<string, Promise<LoadedModule>>()

/** What the code of a package finds while it runs: this React, and a way to ask the API. */
function ensureExtensionRuntime() {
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

function loadBrowserExtensionModule(source: string): Promise<LoadedModule> {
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
): Promise<LoadedModule> {
  const key = `${extensionName}:${assetPath}`
  const existing = moduleCache.get(key)
  if (existing) return existing
  const promise = (async () => {
    ensureExtensionRuntime()
    const source = await getExtensionAssetSource({
      data: { name: extensionName, assetPath },
    })
    return loadBrowserExtensionModule(source)
  })()
  moduleCache.set(key, promise)
  // Forget a failed load so the next mount retries it.
  promise.catch(() => {
    if (moduleCache.get(key) === promise) moduleCache.delete(key)
  })
  return promise
}

/** One component of a package. It says so when the package has none of that name. */
export async function loadExtensionComponent(
  extensionName: string,
  modulePath: string,
  exportName = 'default',
): Promise<React.ComponentType<Record<string, unknown>>> {
  const mod = await loadExtensionModule(extensionName, modulePath)
  const candidate = mod[exportName] ?? mod.default
  if (typeof candidate !== 'function')
    throw new Error(`${modulePath} has no component '${exportName}'.`)
  return candidate as React.ComponentType<Record<string, unknown>>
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
    loadExtensionComponent(extensionName, modulePath, exportName).then(
      (component) => {
        if (active) setComponent(() => component)
      },
      // A page stays whole without what a package adds to it.
      () => undefined,
    )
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
  const matching = React.useContext(InstalledExtensions)
    .filter(({ enabled }) => enabled)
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
    // Its words are as large as those around it.
    <div className="contents text-[13.5px]">
      {matching.map((item) => (
        <MountedExtensionComponent
          key={item.key}
          extensionName={item.extensionName}
          modulePath={item.modulePath}
          exportName={item.exportName}
          componentProps={props}
        />
      ))}
    </div>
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
