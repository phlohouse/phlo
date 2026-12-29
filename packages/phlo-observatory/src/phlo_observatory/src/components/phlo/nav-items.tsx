/** Defines the five areas of Observatory and the pages in each. */
import {
  DatabaseIcon,
  HomeIcon,
  ServerIcon,
  SquareTerminalIcon,
  WorkflowIcon,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { InstalledExtension } from '@/lib/data/api/extensions'
import type { WorkspaceFeatures } from '@/lib/data/api/settings'

export type NavPage = {
  label: string
  to:
    | '/'
    | '/requests'
    | '/assets'
    | '/sources'
    | '/data-products'
    | '/metrics'
    | '/reports'
    | '/map'
    | '/connect'
    | '/query'
    | '/notebooks'
    | '/models'
    | '/changes'
    | '/branches'
    | '/terminal'
    | '/runs'
    | '/incidents'
    | '/pipelines'
    | '/logs'
    | '/services'
    | '/system-health'
    | '/tools'
    | '/backups'
    | '/storage'
    | '/upgrades'
    | '/people'
    | '/personal-data'
    | '/passwords'
    | '/settings/audit-log'
    | '/settings'
    | '/extensions/$name'
  /** The extension a page belongs to. */
  extension?: string
  /** Pages that are not in the menu themselves but belong under this one. */
  covers?: Array<string>
  feature?: keyof WorkspaceFeatures
}

export type NavAreaId = 'home' | 'data' | 'build' | 'runs' | 'lakehouse'
export type NavArea = {
  id: NavAreaId
  label: string
  Icon: LucideIcon
  pages: Array<NavPage>
  /** Pages that belong to the area, and to none of its pages in the menu. */
  covers?: string
}

const areas: Array<NavArea> = [
  {
    id: 'home',
    label: 'Home',
    Icon: HomeIcon,
    pages: [
      { label: 'Home', to: '/' },
      { label: 'Agent requests', to: '/requests' },
    ],
  },
  {
    id: 'data',
    label: 'Data',
    Icon: DatabaseIcon,
    pages: [
      { label: 'Tables', to: '/assets', covers: ['/datasets', '/file-tables'] },
      { label: 'Sources', to: '/sources', covers: ['/workbooks'] },
      {
        label: 'Data products',
        to: '/data-products',
        feature: 'dataProducts',
      },
      { label: 'Metrics', to: '/metrics', feature: 'metrics' },
      { label: 'Reports', to: '/reports', feature: 'reports' },
      { label: 'Map', to: '/map' },
      { label: 'Connect', to: '/connect' },
    ],
  },
  {
    id: 'build',
    label: 'Build',
    Icon: SquareTerminalIcon,
    pages: [
      { label: 'Query', to: '/query', feature: 'query' },
      { label: 'Notebooks', to: '/notebooks', feature: 'notebooks' },
      { label: 'Models', to: '/models', feature: 'transform' },
      { label: 'Changes', to: '/changes', feature: 'transform' },
      { label: 'Branches', to: '/branches', covers: ['/staging'] },
      { label: 'Terminal', to: '/terminal' },
    ],
  },
  {
    id: 'runs',
    label: 'Runs',
    Icon: WorkflowIcon,
    pages: [
      { label: 'All runs', to: '/runs' },
      { label: 'Incidents', to: '/incidents' },
      { label: 'Jobs and schedules', to: '/pipelines' },
      { label: 'Logs', to: '/logs' },
    ],
  },
  {
    id: 'lakehouse',
    label: 'Lakehouse',
    Icon: ServerIcon,
    covers: '/work',
    pages: [
      { label: 'Services', to: '/services' },
      { label: 'System health', to: '/system-health' },
      { label: 'Tools', to: '/tools' },
      { label: 'Upgrades', to: '/upgrades' },
      { label: 'Backups', to: '/backups' },
      { label: 'Storage', to: '/storage' },
      { label: 'People and access', to: '/people' },
      { label: 'Personal data', to: '/personal-data' },
      { label: 'Passwords and keys', to: '/passwords' },
      { label: 'Audit log', to: '/settings/audit-log' },
      { label: 'Settings', to: '/settings' },
    ],
  },
]

/** The menu for a workspace: its switched-on features, and pages that extensions add to Data. */
export function navAreas(
  features?: WorkspaceFeatures,
  extensions: Array<InstalledExtension> = [],
): Array<NavArea> {
  const added = extensions
    .filter((extension) =>
      (extension.manifest.ui?.routes ?? []).some((route) =>
        Boolean(route.module),
      ),
    )
    .flatMap((extension) =>
      (extension.manifest.ui?.nav ?? []).map((item): NavPage => ({
        label: item.title,
        to: '/extensions/$name',
        extension: extension.name,
      })),
    )
  return areas.map((area) => ({
    ...area,
    pages: [
      ...area.pages.filter(
        (page) => !page.feature || !features || features[page.feature],
      ),
      ...(area.id === 'data' ? added : []),
    ],
  }))
}

const under = (pathname: string, path: string) =>
  path === '/'
    ? pathname === '/'
    : pathname === path || pathname.startsWith(`${path}/`)

export const pageKey = (page: NavPage) =>
  [page.to, page.extension].filter(Boolean).join('#')

/** Where someone is in the menu: the page whose address fits best, and its area. */
export function currentPage(
  menu: Array<NavArea>,
  pathname: string,
): { area: NavAreaId; page: string } | null {
  let best: { area: NavAreaId; page: string; fit: number } | null = null
  for (const area of menu)
    for (const page of area.pages) {
      const address = page.extension
        ? `/extensions/${encodeURIComponent(page.extension)}`
        : page.to
      for (const path of [address, ...(page.covers ?? [])]) {
        if (under(pathname, path) && path.length > (best?.fit ?? 0))
          best = { area: area.id, page: pageKey(page), fit: path.length }
      }
    }
  if (best) return { area: best.area, page: best.page }
  const around = menu.find(({ covers }) => covers && under(pathname, covers))
  return around ? { area: around.id, page: '' } : null
}
