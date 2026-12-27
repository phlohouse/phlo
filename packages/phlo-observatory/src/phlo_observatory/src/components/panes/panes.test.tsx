// @vitest-environment jsdom
import * as React from 'react'
import {
  act,
  cleanup,
  createEvent,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import {
  Link,
  Outlet,
  RouterProvider,
  createBrowserHistory,
  createRootRoute,
  createRoute,
  createRouter,
  useBlocker,
} from '@tanstack/react-router'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { usePane, usePanes } from '@/lib/panes/context'
import { PanesProvider } from './panes'
import { PaneStage } from './stage'

let stage = { width: 1200, height: 800 }
let measure = () => {}
let leaves = true
const leaving = vi.fn(() => leaves)

function Shell() {
  if (usePane()) return <Outlet />
  return (
    <PanesProvider env="prod" owner="someone">
      <nav>
        {['/a', '/b', '/settings', '/settings/audit-log'].map((to) => (
          <Link key={to} to={to}>
            Menu {to}
          </Link>
        ))}
      </nav>
      <main>
        <Room />
        <PaneStage>
          <Outlet />
        </PaneStage>
      </main>
    </PanesProvider>
  )
}

const Room = () => <p>{usePanes()?.hasRoom ? 'Room' : 'No room'}</p>

function Page({ name }: { name: string }) {
  return (
    <label>
      Words of {name} <input />
    </label>
  )
}

/** A page with something that is not saved. */
function Settings() {
  const [changed, setChanged] = React.useState(false)
  useBlocker({
    shouldBlockFn: () => changed && !leaving(),
    enableBeforeUnload: () => changed,
  })
  return (
    <button type="button" onClick={() => setChanged(true)}>
      {changed ? 'Changed' : 'Change'}
    </button>
  )
}

function open(path: string) {
  window.history.replaceState(null, '', path)
  const root = createRootRoute({ component: Outlet })
  const app = createRoute({
    getParentRoute: () => root,
    id: '_app',
    component: Shell,
  })
  const page = (at: string, component: () => React.JSX.Element) =>
    createRoute({
      getParentRoute: () => app,
      path: at,
      component,
      head: () => ({ meta: [{ title: `Page ${at} · phlo` }] }),
    })
  const router = createRouter({
    routeTree: root.addChildren([
      app.addChildren([
        page('/a', () => <Page name="a" />),
        page('/b', () => <Page name="b" />),
        page('/settings', Settings),
        page('/settings/audit-log', () => <Page name="audit" />),
      ]),
    ]),
    history: createBrowserHistory(),
  })
  // reason: the app's own routes are what the types know, and these stand in for them.
  render(<RouterProvider router={router as never} />)
}

const beside = async (to: string) => {
  const user = userEvent.setup()
  await user.keyboard('{Alt>}')
  await user.click(screen.getByRole('link', { name: `Menu ${to}` }))
  await user.keyboard('{/Alt}')
}
const menu = (to: string) =>
  userEvent.click(screen.getByRole('link', { name: `Menu ${to}` }))
const panes = () =>
  screen.queryAllByRole('region').map((one) => one.getAttribute('aria-label'))
const pane = (name: string) =>
  within(screen.getByRole('region', { name: `Page ${name}` }))

beforeEach(() => {
  stage = { width: 1200, height: 800 }
  leaves = true
  leaving.mockClear()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(heard: () => void) {
        measure = heard
      }
      observe() {
        measure()
      }
      disconnect() {}
    },
  )
  for (const [name, side] of [
    ['clientWidth', 'width'],
    ['clientHeight', 'height'],
  ] as const)
    vi.spyOn(HTMLElement.prototype, name, 'get').mockImplementation(
      () => stage[side],
    )
  vi.spyOn(window, 'open').mockReturnValue(null)
  vi.spyOn(window, 'scrollTo').mockReturnValue(undefined)
})
afterEach(() => {
  cleanup()
  window.sessionStorage.clear()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('pages beside each other', () => {
  it('opens a link beside the page, and the menu then goes by that one', async () => {
    open('/a')
    await userEvent.type(await screen.findByLabelText('Words of a'), 'kept')
    expect(panes()).toEqual([])
    await beside('/b')
    await screen.findByLabelText('Words of b')
    expect(panes()).toEqual(['Page /a', 'Page /b'])
    expect(screen.getByDisplayValue('kept')).toBeTruthy()
    expect(window.location.pathname).toBe('/a')
    await menu('/settings/audit-log')
    await screen.findByLabelText('Words of audit')
    expect(panes()).toEqual(['Page /a', 'Page /settings/audit-log'])
    await userEvent.click(
      pane('/settings/audit-log').getByRole('button', { name: 'Back' }),
    )
    await screen.findByLabelText('Words of b')
    expect((await axe(document.body)).violations).toEqual([])
  })

  it('has them again after the tab is loaded again', async () => {
    open('/a')
    await screen.findByLabelText('Words of a')
    await beside('/b')
    await screen.findByLabelText('Words of b')
    cleanup()
    open('/a')
    await screen.findByLabelText('Words of b')
    expect(panes()).toEqual(['Page /a', 'Page /b'])
  })

  it('has one of a page that keeps work, and asks before it closes', async () => {
    open('/a')
    await screen.findByLabelText('Words of a')
    await beside('/settings')
    await userEvent.click(await screen.findByRole('button', { name: 'Change' }))
    leaves = false
    // A second one is not opened, and nothing is asked, since nothing is left.
    await userEvent.click(screen.getByLabelText('Words of a'))
    await menu('/settings')
    await waitFor(() =>
      expect(screen.getByRole('region', { name: 'Page /settings' })).toBe(
        document.activeElement,
      ),
    )
    expect(leaving).not.toHaveBeenCalled()
    const close = () =>
      userEvent.click(
        screen.getByRole('button', { name: 'Close Page /settings' }),
      )
    await close()
    expect(leaving).toHaveBeenCalledOnce()
    expect(panes()).toHaveLength(2)
    expect(
      fireEvent(window, new Event('beforeunload', { cancelable: true })),
    ).toBe(false)
    leaves = true
    await close()
    await waitFor(() => expect(panes()).toEqual([]))
    expect(screen.getByLabelText('Words of a')).toBeTruthy()
  })

  it('puts another page in the place of the main one when that closes', async () => {
    open('/a')
    await screen.findByLabelText('Words of a')
    await beside('/b')
    await screen.findByLabelText('Words of b')
    await userEvent.click(screen.getByRole('button', { name: 'Close Page /a' }))
    await waitFor(() => expect(window.location.pathname).toBe('/b'))
    await waitFor(() => expect(panes()).toEqual([]))
    expect(screen.getByLabelText('Words of b')).toBeTruthy()
  })

  it('shows one at a time without room, and opens a tab for one more', async () => {
    open('/a')
    await screen.findByLabelText('Words of a')
    await beside('/b')
    await screen.findByLabelText('Words of b')
    stage = { width: 390, height: 500 }
    act(() => measure())
    expect(panes()).toEqual(['Page /b'])
    expect(screen.getByText('No room')).toBeTruthy()
    const list = within(screen.getByRole('list', { name: 'Open pages' }))
    await userEvent.click(list.getByRole('button', { name: 'Page /a' }))
    expect(panes()).toEqual(['Page /a'])
    await beside('/settings/audit-log')
    expect(window.open).toHaveBeenCalledWith(
      expect.stringContaining('/settings/audit-log'),
      '_blank',
      'noopener',
    )
  })

  it('moves the line between two with the keyboard', async () => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(
      new DOMRect(0, 0, 1200, 800),
    )
    open('/a')
    await screen.findByLabelText('Words of a')
    await beside('/b')
    const line = await screen.findByRole('separator')
    expect(line.getAttribute('aria-valuenow')).toBe('50')
    fireEvent.keyDown(line, { key: 'ArrowRight', shiftKey: true })
    expect(line.getAttribute('aria-valuenow')).toBe('55')
    fireEvent.keyDown(line, { key: 'Enter' })
    expect(line.getAttribute('aria-valuenow')).toBe('50')
    fireEvent.keyDown(line, { key: 'Home' })
    expect(line.getAttribute('aria-valuenow')).toBe('33')
    fireEvent.keyDown(line, { key: 'End' })
    expect(line.getAttribute('aria-valuenow')).toBe('67')
  })

  it.each([
    ['room for it', 800, true],
    ['no room for it', 500, false],
  ])(
    'shows where a pane can go when there is %s there',
    async (_, height, can) => {
      vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(
        new DOMRect(0, 0, 1200, height),
      )
      open('/a')
      await screen.findByLabelText('Words of a')
      await beside('/b')
      const moved = await screen.findByRole('region', { name: 'Page /b' })
      const kept = new Map<string, string>()
      const dataTransfer = {
        setData: (type: string, value: string) => kept.set(type, value),
        getData: (type: string) => kept.get(type) ?? '',
        setDragImage: () => {},
        get types() {
          return [...kept.keys()]
        },
      }
      const bar = moved.querySelector('[draggable="true"]')
      if (!bar) throw new Error('There is no bar.')
      fireEvent.dragStart(bar, { dataTransfer })
      const places = await waitFor(() => {
        const found = [...document.querySelectorAll('.z-40')]
        expect(found).toHaveLength(2)
        return found
      })
      // Below the other one, and then on itself.
      const over = (place: Element) => {
        const event = createEvent.dragOver(place, { dataTransfer })
        Object.defineProperties(event, {
          clientX: { value: 600 },
          clientY: { value: height - 1 },
        })
        fireEvent(place, event)
        return place.childElementCount > 0
      }
      expect(places.map(over)).toEqual([can, false])
    },
  )
})
