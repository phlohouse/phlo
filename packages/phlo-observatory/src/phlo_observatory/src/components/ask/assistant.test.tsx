// @vitest-environment jsdom
/** Checks the way into Ask phlo's own page and back, with the real router. */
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
import { AssistantProvider, useAssistant } from './assistant'

vi.mock('@/lib/data/api/assistant', () => ({
  getAssistant: () => Promise.resolve({ enabled: true, ready: true }),
}))

beforeEach(() => {
  vi.stubGlobal('scrollTo', vi.fn())
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

function Shell() {
  const { shows, full, open, fill, leave } = useAssistant()
  return (
    <>
      <p>{full ? 'as the page' : open ? 'beside it' : 'closed'}</p>
      {shows ? <button onClick={() => fill(null)}>fill</button> : null}
      <button onClick={() => leave(true)}>beside</button>
      <button onClick={() => leave(false)}>close</button>
      <Outlet />
    </>
  )
}

it.each([
  ['beside', 'beside it'],
  ['close', 'closed'],
])('goes back to the page before with %s', async (button, then) => {
  const root = createRootRoute({
    component: () => (
      <AssistantProvider env="prod" away={false}>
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
    history: createMemoryHistory({ initialEntries: ['/runs?env=prod&run=r1'] }),
  })
  render(<RouterProvider router={router as never} />)
  await userEvent.click(await screen.findByRole('button', { name: 'fill' }))
  await screen.findByText('as the page')
  await screen.findByRole('heading', { name: '/ask' })
  await userEvent.click(screen.getByRole('button', { name: button }))
  await screen.findByRole('heading', { name: '/runs' })
  await screen.findByText(then)
  expect(router.state.location.search).toEqual({ env: 'prod', run: 'r1' })
})
