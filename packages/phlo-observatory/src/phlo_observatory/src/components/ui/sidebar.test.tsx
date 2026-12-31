// @vitest-environment jsdom
/** The menu works with any router, and says where someone is and what needs them. */
import { cleanup, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { currentPage } from '@/lib/navigation'
import { MobileTabBar } from './mobile-bars'
import { Sidebar } from './sidebar'
import type { MenuArea, RenderLink } from '@/lib/navigation'

const Icon = () => null
const menu: Array<MenuArea> = [
  {
    id: 'garden',
    label: 'Garden',
    Icon,
    pages: [
      { label: 'Beds', to: '/' },
      { label: 'Harvest', to: '/harvest', covers: ['/kilos'] },
    ],
  },
  {
    id: 'tools',
    label: 'Tools',
    Icon,
    pages: [{ label: 'Tools', to: '/tools' }],
  },
]
const badges = {
  garden: [{ count: 2, tone: 'bad' as const, says: '2 dry beds', page: '/' }],
}

afterEach(cleanup)

it('marks the page that covers an address', () => {
  render(<Sidebar menu={menu} current={currentPage(menu, '/kilos/may')} />)
  const link = screen.getByRole('link', { name: 'Harvest' })
  expect(link.getAttribute('aria-current')).toBe('page')
  expect(link.getAttribute('href')).toBe('/harvest')
})

it('puts a number beside its page, and beside the area when that is closed', () => {
  const { rerender } = render(
    <Sidebar menu={menu} current={currentPage(menu, '/')} badges={badges} />,
  )
  expect(screen.getByRole('link', { name: /Beds.*2 dry beds/ })).toBeTruthy()
  rerender(
    <Sidebar
      menu={menu}
      current={currentPage(menu, '/tools')}
      badges={badges}
    />,
  )
  expect(screen.queryByRole('link', { name: /Beds/ })).toBeNull()
  expect(screen.getByRole('link', { name: /Garden.*2 dry beds/ })).toBeTruthy()
})

it('draws its links with the router of the app', () => {
  const renderLink = vi.fn<RenderLink>(({ to, children }) => (
    <a href={`/app${to}`}>{children}</a>
  ))
  render(<MobileTabBar menu={menu} current={null} renderLink={renderLink} />)
  const bar = within(screen.getByRole('navigation'))
  expect(bar.getAllByRole('link').map((a) => a.getAttribute('href'))).toEqual([
    '/app/',
    '/app/tools',
  ])
})
