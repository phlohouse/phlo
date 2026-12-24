// @vitest-environment jsdom
/** "Search or do" offers only what can be done in this project. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { ActionAvailabilityProvider } from './action-availability'
import { CommandPaletteProvider } from './command-palette'

vi.mock('@tanstack/react-router', () => ({ useNavigate: () => vi.fn() }))
vi.mock('@/lib/data/api/action-availability', () => ({
  getActionAvailability: vi.fn(),
}))
vi.mock('@/lib/data/api/tables', () => ({
  getAllTables: () => Promise.resolve([]),
}))
vi.mock('@/lib/data/api/pipelines', () => ({
  getPipelineList: () => Promise.resolve({ jobs: [] }),
}))
vi.mock('@/lib/data/api/incidents', () => ({
  getIncidentList: () => Promise.resolve({ incidents: [] }),
}))
afterEach(cleanup)

it.each([true, false])(
  'offers a new branch when tables have branches: %s',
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
    )
    fireEvent.keyDown(window, { key: 'k', ctrlKey: true })
    expect(await screen.findByText('New incident')).toBeTruthy()
    expect(screen.queryByText('New branch') !== null).toBe(allowed)
  },
)
