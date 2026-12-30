/** Finds the pages that installed packages bring to Observatory. */
import * as React from 'react'
import type { AddedPage, InstalledExtension } from '@/lib/data/api/extensions'

/**
 * Where a link leads, for a page that a package may bring. The router's types list only
 * Observatory's own pages, so they cannot check this address, or what the search says.
 */
export const leadsTo = (path: string, search: Record<string, unknown>) =>
  ({ to: path, search }) as unknown as { to: '/'; search: { env: string } }

/** An address below a page belongs to that page too. */
const holds = (page: string, path: string) =>
  path === page || path.startsWith(`${page}/`)

/** The part of an address that comes after a page's own, such as `/sales` or nothing. */
export const below = (page: string, path: string) => path.slice(page.length)

const routesOf = ({ manifest }: InstalledExtension): Array<AddedPage> =>
  (manifest.ui?.routes ?? []).filter(({ module }) => Boolean(module))

/** Which package has a page for an address. The page whose own address is longest fits best. */
export function addedPage(
  extensions: Array<InstalledExtension>,
  path: string,
): { extension: string; title: string; route: AddedPage } | null {
  const [best] = extensions
    .filter(({ enabled }) => enabled)
    .flatMap((extension) =>
      routesOf(extension)
        .filter((route) => holds(route.path, path))
        .map((route) => ({ extension, route })),
    )
    .sort((a, b) => b.route.path.length - a.route.path.length)
  if (!best) return null
  const { extension, route } = best
  const named = extension.manifest.ui?.nav?.find(({ to }) => to === route.path)
  return {
    extension: extension.name,
    title: named?.title ?? route.title ?? extension.name,
    route,
  }
}

/** The packages that are here now, for a link that needs the page of one. */
export const InstalledExtensions = React.createContext<
  Array<InstalledExtension>
>([])
