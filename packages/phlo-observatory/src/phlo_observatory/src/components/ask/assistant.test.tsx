// @vitest-environment jsdom
/** Checks the way into Flo's own page and back, with the real router. */
import {
  Outlet,
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
} from '@tanstack/react-router'
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { keepChat } from '@/lib/kept-chat'
import { forgetReads } from '@/lib/use-read'
import { AssistantProvider, useAssistant } from './assistant'

const { getAssistant } = vi.hoisted(() => ({ getAssistant: vi.fn() }))
vi.mock('@/lib/data/api/assistant', () => ({ getAssistant }))

beforeEach(() => {
  forgetReads()
  window.sessionStorage.clear()
  getAssistant.mockResolvedValue({ enabled: true, ready: true })
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function Shell() {
  const { shows, full, open, setOpen, fill, leave } = useAssistant()
  return (
    <>
      <p>{full ? 'as the page' : open ? 'beside it' : 'closed'}</p>
      {shows ? <button onClick={() => fill(null)}>fill</button> : null}
      <button onClick={() => setOpen(!open)}>ask</button>
      <button onClick={() => leave(true)}>beside</button>
      <button onClick={() => leave(false)}>close</button>
      <Outlet />
    </>
  )
}

function load(owner = 'ada', address = '/runs?env=prod&run=r1') {
  const root = createRootRoute({
    component: () => (
      <AssistantProvider env="prod" owner={owner} away={false}>
        <Shell />
      </AssistantProvider>
    ),
  })
  const at = (path: string) =>
    createRoute({
      getParentRoute: () => root,
      path,
      component: () => <h1>{path}</h1>,
    })
  const router = createRouter({
    routeTree: root.addChildren([at('/runs'), at('/ask')]),
    history: createMemoryHistory({ initialEntries: [address] }),
  })
  const { unmount } = render(<RouterProvider router={router as never} />)
  return { router, unmount }
}

it.each([
  ['beside', 'beside it'],
  ['close', 'closed'],
])('goes back to the page before with %s', async (button, then) => {
  const { router } = load()
  await userEvent.click(await screen.findByRole('button', { name: 'fill' }))
  await screen.findByText('as the page')
  await screen.findByRole('heading', { name: '/ask' })
  await userEvent.click(screen.getByRole('button', { name: button }))
  await screen.findByRole('heading', { name: '/runs' })
  await screen.findByText(then)
  expect(router.state.location.search).toEqual({ env: 'prod', run: 'r1' })
})

it('is open again after the page is loaded again, for the same person', async () => {
  const first = load()
  await userEvent.click(await screen.findByRole('button', { name: 'ask' }))
  await screen.findByText('beside it')
  first.unmount()

  const second = load()
  await screen.findByText('beside it')
  second.unmount()

  const other = load('bob')
  await screen.findByText('closed')
  other.unmount()

  const third = load()
  await screen.findByText('beside it')
  await userEvent.click(screen.getByRole('button', { name: 'ask' }))
  third.unmount()
  load()
  await screen.findByRole('button', { name: 'fill' })
  screen.getByText('closed')
})

it('keeps its place while nothing answers, and comes back by itself', async () => {
  keepChat('ada', { open: true })
  vi.useFakeTimers({ shouldAdvanceTime: true })
  getAssistant.mockRejectedValueOnce(new Error('It is starting.'))
  load()
  await screen.findByText('beside it')
  expect(screen.queryByRole('button', { name: 'fill' })).toBeNull()
  await vi.advanceTimersByTimeAsync(5100)
  await screen.findByRole('button', { name: 'fill' })
  screen.getByText('beside it')
})

it('is not beside its own page while nothing answers', async () => {
  keepChat('ada', { open: true })
  vi.useFakeTimers({ shouldAdvanceTime: true })
  getAssistant.mockRejectedValueOnce(new Error('It is starting.'))
  load('ada', '/ask?env=prod')
  await screen.findByRole('heading', { name: '/ask' })
  screen.getByText('closed')
  await vi.advanceTimersByTimeAsync(5100)
  await screen.findByText('as the page')
})
