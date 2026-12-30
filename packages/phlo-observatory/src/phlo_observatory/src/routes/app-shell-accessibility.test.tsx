// @vitest-environment jsdom
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { ThemeProvider } from '@/lib/theme'
import { activity } from '@/lib/activity.fixture'
import { Route } from './_app'
import type * as React from 'react'

let away = false
const router = {
  invalidate: vi.fn(),
  history: {
    block: () => () => undefined,
    location: { href: '/runs', state: {} },
  },
}
vi.mock('@/lib/reach', () => ({
  answers: () => Promise.resolve(false),
  useAway: () => null,
  useComesBack: () => undefined,
}))
vi.mock('@tanstack/react-router', () => ({
  getRouteApi: () => ({
    useRouteContext: () => ({
      environments: [{ env: 'prod', status: 'available' }],
    }),
  }),
  createFileRoute: () => (options: { component?: React.ComponentType }) => ({
    options,
    useRouteContext: () => ({ away, capabilityPages: [] }),
    useLoaderData: () => ({
      env: 'prod',
      panelErrors: [],
      activity: activity(),
      services: [],
      asked: 0,
      extensions: [],
      workspaceFeatures: {},
      me: {
        principal_type: 'user',
        subject: 'shell-test',
        email: null,
        roles: ['admin'],
        role: null,
        usable_roles: ['admin'],
        permissions: {},
      },
      incidents: [],
    }),
  }),
  Link: ({
    to,
    children,
    'aria-label': label,
  }: {
    to?: string
    children: React.ReactNode
    'aria-label'?: string
  }) => (
    <a href={to ?? '/'} aria-label={label}>
      {children}
    </a>
  ),
  RouterContextProvider: ({ children }: { children: React.ReactNode }) =>
    children,
  Outlet: () => <h1>Current route content</h1>,
  useNavigate: () => () => undefined,
  useRouter: () => router,
  useRouterState: ({
    select,
  }: {
    select: (state: {
      matches: Array<never>
      location: { pathname: string; href: string; state: object }
    }) => unknown
  }) =>
    select({
      matches: [],
      location: { pathname: '/runs', href: '/runs', state: {} },
    }),
}))

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  away = false
})

describe('the AppLayout shell', () => {
  it('exposes the real navigation landmarks and focuses main from its skip link', async () => {
    const user = userEvent.setup()
    const Shell = Route.options.component
    if (!Shell) throw new Error('AppLayout is not registered on the route.')
    render(
      <ThemeProvider>
        <Shell />
      </ThemeProvider>,
    )

    const skipLink = screen.getByRole('link', { name: 'Skip to main content' })
    expect(
      screen.getByRole('navigation', { name: 'Primary navigation' }),
    ).toBeTruthy()
    expect(
      screen.getByRole('navigation', { name: 'Mobile navigation' }),
    ).toBeTruthy()
    // The menu shows the pages of Runs here, so its number is on the page it is about.
    for (const [name, counted] of [
      ['Primary navigation', /^All runs.*2 problems/],
      ['Mobile navigation', /^Runs.*2 problems/],
    ] as const) {
      const navigation = within(screen.getByRole('navigation', { name }))
      for (const area of ['Home', 'Data', 'Build', 'Lakehouse'])
        expect(navigation.getByRole('link', { name: area })).toBeTruthy()
      expect(
        navigation.getByRole('link', { name: counted }).getAttribute('href'),
      ).toBe('/runs')
    }
    const main = screen.getByRole('main')
    expect(main.id).toBe('main-content')

    await user.tab()
    expect(document.activeElement).toBe(skipLink)
    await user.keyboard('{Enter}')
    expect(window.location.hash).toBe('#main-content')
    const results = await axe(document.body)
    expect(results.violations).toEqual([])
  })

  it('keeps the menu and says what is wrong while the API is away', () => {
    away = true
    const Shell = Route.options.component
    if (!Shell) throw new Error('AppLayout is not registered on the route.')
    render(
      <ThemeProvider>
        <Shell />
      </ThemeProvider>,
    )
    expect(
      screen.getByRole('navigation', { name: 'Primary navigation' }),
    ).toBeTruthy()
    expect(screen.getByText(/API is not answering/)).toBeTruthy()
    expect(screen.getByText('uv run phlo services start')).toBeTruthy()
    expect(screen.queryByText('Current route content')).toBeNull()
  })
})
