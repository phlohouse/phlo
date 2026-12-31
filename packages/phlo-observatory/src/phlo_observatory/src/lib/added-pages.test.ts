/** Which pages the project's capabilities and the installed packages bring, and where they are. */
import { describe, expect, it } from 'vitest'
import { navAreas } from '@/components/phlo/nav-items'
import { currentPage } from '@/lib/navigation'
import { addedPage, below } from './added-pages'
import { branchesPage } from './branches-page.fixture'
import { requirePage } from './capability-pages'
import type { InstalledExtension } from './data/api/extensions'

const features = { metrics: true, dataProducts: true }
const orchard: InstalledExtension = {
  name: 'orchard',
  assets_base_path: '/api/v1/extensions/orchard/assets',
  enabled: true,
  manifest: {
    name: 'orchard',
    version: '1.0.0',
    ui: {
      routes: [
        {
          path: '/pruning',
          module: '/pruning.js',
          export: 'PruningPage',
          whole_page: true,
        },
      ],
      nav: [{ title: 'Pruning', to: '/pruning', area: 'build' }],
    },
  },
}
const off = { ...orchard, enabled: false }
const labels = (...menu: Parameters<typeof navAreas>) =>
  navAreas(...menu).flatMap(({ pages }) => pages.map(({ label }) => label))

describe('the pages for what a project can do', () => {
  it('has Branches only where something provides them', () => {
    expect(labels(features, [], [])).not.toContain('Branches')
    expect(labels(features, [], [branchesPage])).toContain('Branches')
  })

  it.each([
    ['query', 'Query'],
    ['notebooks', 'Notebooks'],
    ['reports', 'Reports'],
    ['models', 'Models'],
    ['changes', 'Changes'],
  ] as const)('has %s only where something fills it', (page, label) => {
    const filled = { page, provider: 'Made up', actions: [] }
    expect(labels(features, [], [branchesPage])).not.toContain(label)
    expect(labels(features, [], [filled])).toContain(label)
  })

  it('has Checked first only where runs are', () => {
    expect(labels(features, [], [branchesPage])).not.toContain('Checked first')
    const checked = {
      page: 'checked_first' as const,
      provider: null,
      actions: [],
    }
    expect(labels(features, [], [checked])).toContain('Checked first')
  })

  it('leads nowhere by address either, unless nobody knows yet', () => {
    const open = (
      away: boolean,
      ...capabilityPages: Array<typeof branchesPage>
    ) => requirePage('branches', { away, capabilityPages })
    expect(() => open(false)).toThrow()
    expect(() => open(false, branchesPage)).not.toThrow()
    expect(() => open(true)).not.toThrow()
  })
})

describe('the pages of packages', () => {
  it('has a page only where a package that is switched on brings it', () => {
    expect(addedPage([], '/pruning')).toBeNull()
    expect(addedPage([off], '/pruning')).toBeNull()
    expect(addedPage([orchard], '/pruning')).toMatchObject({
      extension: 'orchard',
      title: 'Pruning',
    })
    expect(labels(features, [off], [])).not.toContain('Pruning')
  })

  it('gives a page the addresses below it, and no others', () => {
    expect(addedPage([orchard], '/pruning/a/b')).not.toBeNull()
    expect(addedPage([orchard], '/pruning-old')).toBeNull()
    expect(below('/pruning', '/pruning/a/b')).toBe('/a/b')
  })

  it('puts a page in the area that its package names', () => {
    const menu = navAreas(features, [orchard], [])
    const build = menu.find(({ id }) => id === 'build')
    expect(build?.pages.at(-1)).toEqual({ label: 'Pruning', to: '/pruning' })
    expect(currentPage(menu, '/pruning')).toEqual({
      area: 'build',
      page: '/pruning',
    })
  })

  it('puts a page that is not in the menu under the one that its package names', () => {
    const { manifest } = orchard
    const routes = [
      { path: '/trees', module: '/a.js', whole_page: true, under: '/sources' },
    ]
    const trees = { ...orchard, manifest: { ...manifest, ui: { routes } } }
    const at = (...installed: Array<InstalledExtension>) =>
      currentPage(navAreas(features, installed, []), '/trees/oak')
    expect(at(trees)).toEqual({ area: 'data', page: '/sources' })
    expect(at({ ...trees, enabled: false })).toBeNull()
  })

  it('lists no page whose package brings nothing to open', () => {
    const { manifest } = orchard
    const empty = {
      ...orchard,
      manifest: { ...manifest, ui: { ...manifest.ui, routes: [] } },
    }
    expect(labels(features, [empty], [])).not.toContain('Pruning')
  })
})
