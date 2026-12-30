/** Defines the five areas of Observatory and the pages in each. */
import {
  DatabaseIcon,
  HomeIcon,
  ServerIcon,
  SquareTerminalIcon,
  WorkflowIcon,
} from 'lucide-react'
import { addedPage } from '@/lib/added-pages'
import type { LucideIcon } from 'lucide-react'
import type { CapabilityPage, CapabilityPageName } from '@/lib/capability-pages'
import type { InstalledExtension } from '@/lib/data/api/extensions'
import type { WorkspaceFeatures } from '@/lib/data/api/settings'

type OwnAddress =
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
  | '/checked-first'
  | '/incidents'
  | '/jobs'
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

export type NavPage<TAddress extends string = string> = {
  label: string
  to: TAddress
  /** Pages that are not in the menu themselves but belong under this one. */
  covers?: Array<string>
  feature?: keyof WorkspaceFeatures
  /** Only where something installed can fill it. */
  capability?: CapabilityPageName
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
type OwnArea = NavArea & { pages: Array<NavPage<OwnAddress>> }

const areas: Array<OwnArea> = [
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
      { label: 'Tables', to: '/assets', covers: ['/file-tables'] },
      { label: 'Sources', to: '/sources' },
      {
        label: 'Data products',
        to: '/data-products',
        feature: 'dataProducts',
      },
      { label: 'Metrics', to: '/metrics', feature: 'metrics' },
      { label: 'Reports', to: '/reports', capability: 'reports' },
      { label: 'Map', to: '/map' },
      { label: 'Connect', to: '/connect' },
    ],
  },
  {
    id: 'build',
    label: 'Build',
    Icon: SquareTerminalIcon,
    covers: '/staging',
    pages: [
      { label: 'Query', to: '/query', capability: 'query' },
      { label: 'Notebooks', to: '/notebooks', capability: 'notebooks' },
      { label: 'Models', to: '/models', capability: 'models' },
      { label: 'Changes', to: '/changes', capability: 'changes' },
      { label: 'Branches', to: '/branches', capability: 'branches' },
      { label: 'Terminal', to: '/terminal' },
    ],
  },
  {
    id: 'runs',
    label: 'Runs',
    Icon: WorkflowIcon,
    pages: [
      { label: 'All runs', to: '/runs' },
      {
        label: 'Checked first',
        to: '/checked-first',
        capability: 'checked_first',
      },
      { label: 'Incidents', to: '/incidents' },
      { label: 'Jobs and schedules', to: '/jobs' },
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

/** The menu for a project: what is switched on, what it can do, and the pages of packages. */
export function navAreas(
  features: WorkspaceFeatures,
  extensions: Array<InstalledExtension>,
  capabilityPages: Array<CapabilityPage>,
): Array<NavArea> {
  const there = new Set(capabilityPages.map(({ page }) => page))
  const added = extensions
    .filter(({ enabled }) => enabled)
    .flatMap(({ manifest }) =>
      (manifest.ui?.nav ?? []).filter(({ to }) => addedPage(extensions, to)),
    )
  // A page of a package that is not in the menu can belong to one that is.
  const covered = extensions
    .filter(({ enabled }) => enabled)
    .flatMap(({ manifest }) => manifest.ui?.routes ?? [])
  const covering = (page: NavPage): NavPage => {
    const more = covered.filter(({ under: to }) => to === page.to)
    return more.length
      ? {
          ...page,
          covers: [...(page.covers ?? []), ...more.map(({ path }) => path)],
        }
      : page
  }
  return areas.map((area) => ({
    ...area,
    pages: [
      ...area.pages.filter(
        ({ feature, capability }) =>
          (!feature || features[feature]) &&
          (!capability || there.has(capability)),
      ),
      ...added
        .filter((item) => item.area === area.id)
        .map(({ title, to }): NavPage => ({ label: title, to })),
    ].map(covering),
  }))
}

const under = (pathname: string, path: string) =>
  path === '/'
    ? pathname === '/'
    : pathname === path || pathname.startsWith(`${path}/`)

/** Where someone is in the menu: the page whose address fits best, and its area. */
export function currentPage(
  menu: Array<NavArea>,
  pathname: string,
): { area: NavAreaId; page: string } | null {
  let best: { area: NavAreaId; page: string; fit: number } | null = null
  for (const area of menu)
    for (const page of area.pages) {
      for (const path of [page.to, ...(page.covers ?? [])]) {
        if (under(pathname, path) && path.length > (best?.fit ?? 0))
          best = { area: area.id, page: page.to, fit: path.length }
      }
    }
  if (best) return { area: best.area, page: best.page }
  const around = menu.find(({ covers }) => covers && under(pathname, covers))
  return around ? { area: around.id, page: '' } : null
}
