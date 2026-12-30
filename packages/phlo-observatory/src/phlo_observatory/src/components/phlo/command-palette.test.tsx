// @vitest-environment jsdom
/** "Search or do" offers only what can be done in this project. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { WithBranches } from '@/lib/branches-page.fixture'
import { ActionAvailabilityProvider } from './action-availability'
import { CommandPaletteProvider } from './command-palette'
import type * as React from 'react'

const { navigate, saved } = vi.hoisted(() => ({
  navigate: vi.fn(),
  saved: vi.fn(),
}))
vi.mock('@tanstack/react-router', () => ({
  useNavigate: () => navigate,
  useRouter: () => ({}),
}))
vi.mock('@/lib/data/api/query', () => ({ getSavedQueries: saved }))
vi.mock('@/lib/data/api/notebooks', () => ({
  getNotebookPaths: () => Promise.resolve(['notebooks/late-orders.ipynb']),
}))
vi.mock('@/lib/data/api/action-availability', () => ({
  getActionAvailability: vi.fn(),
}))
vi.mock('@/lib/data/api/tables', () => ({
  getAllTables: () => Promise.resolve([]),
}))
vi.mock('@/lib/data/api/jobs', () => ({
  getJobs: () => Promise.resolve({ jobs: [] }),
}))
vi.mock('@/lib/data/api/incidents', () => ({
  getIncidentList: () => Promise.resolve({ incidents: [] }),
}))
afterEach(cleanup)

it.each([true, false])(
  'offers a new branch when this person may make one: %s',
  async (allowed) => {
    render(
      <ActionAvailabilityProvider
        env="sandbox"
        initial={{
          env: 'sandbox',
          actions: { v1_branch_create: { allowed, reason: null } },
        }}
      >
        <CommandPaletteProvider env="sandbox" menu={[]}>
          Page
        </CommandPaletteProvider>
      </ActionAvailabilityProvider>,
      { wrapper: WithBranches },
    )
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(await screen.findByText('New incident')).toBeTruthy()
    expect(screen.queryByText('New branch') !== null).toBe(allowed)
  },
)

it('offers no new branch where no package brings the Branches page', async () => {
  render(
    <ActionAvailabilityProvider
      env="sandbox"
      initial={{
        env: 'sandbox',
        actions: { v1_branch_create: { allowed: true, reason: null } },
      }}
    >
      <CommandPaletteProvider env="sandbox" menu={[]}>
        Page
      </CommandPaletteProvider>
    </ActionAvailabilityProvider>,
  )
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
  expect(await screen.findByText('New incident')).toBeTruthy()
  expect(screen.queryByText('New branch')).toBeNull()
})

const build = [
  {
    label: 'Build',
    Icon: () => null,
    pages: [
      { label: 'Query', to: '/query' },
      { label: 'Notebooks', to: '/notebooks' },
    ],
  },
] as unknown as React.ComponentProps<typeof CommandPaletteProvider>['menu']

const search = (menu: typeof build) => {
  render(
    <ActionAvailabilityProvider
      env="sandbox"
      initial={{ env: 'sandbox', actions: {} }}
    >
      <CommandPaletteProvider env="sandbox" menu={menu}>
        Page
      </CommandPaletteProvider>
    </ActionAvailabilityProvider>,
  )
  fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
  fireEvent.change(screen.getByRole('combobox'), { target: { value: 'late' } })
}

it('finds saved queries and notebooks, and opens them', async () => {
  saved.mockResolvedValue([{ id: 'q1', name: 'Late orders by day' }])
  search(build)
  expect(
    await screen.findByRole('option', { name: 'notebooks/late-orders.ipynb' }),
  ).toBeTruthy()
  fireEvent.click(
    await screen.findByRole('option', { name: 'Late orders by day' }),
  )
  expect(navigate).toHaveBeenCalledWith({
    to: '/query',
    search: { env: 'sandbox', query: 'q1' },
  })
})

it('says what it could not search, and still finds the rest', async () => {
  saved.mockRejectedValue(new Error('down'))
  search(build)
  expect(
    await screen.findByText(/Saved queries can’t be searched/),
  ).toBeTruthy()
  expect(screen.getByRole('option', { name: /late-orders/ })).toBeTruthy()
})

it('opens another tool in a new tab, or says why it does not', async () => {
  saved.mockResolvedValue([])
  const opened = vi.spyOn(window, 'open').mockReturnValue(null)
  const charts = {
    service: 'charts',
    title: 'Charts',
    address: 'http://localhost:10007/',
    shut: null,
    inside: false,
    first: null,
    password: null,
  }
  const grids = { ...charts, service: 'grids', title: 'Grids' }
  render(
    <ActionAvailabilityProvider
      env="sandbox"
      initial={{ env: 'sandbox', actions: {} }}
    >
      <CommandPaletteProvider
        env="sandbox"
        menu={[]}
        tools={[charts, { ...grids, shut: 'stopped' }]}
      >
        Page
      </CommandPaletteProvider>
    </ActionAvailabilityProvider>,
  )
  const pick = async (name: RegExp) => {
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    fireEvent.change(screen.getByRole('combobox'), {
      target: { value: 'open' },
    })
    fireEvent.click(await screen.findByRole('option', { name }))
  }
  await pick(/Open Charts/)
  expect(opened).toHaveBeenCalledWith(charts.address, '_blank', 'noopener')
  await pick(/Open Grids.*Someone stopped Grids/)
  expect(navigate).toHaveBeenCalledWith({
    to: '/services',
    search: { env: 'sandbox', pick: 'grids' },
  })
})
