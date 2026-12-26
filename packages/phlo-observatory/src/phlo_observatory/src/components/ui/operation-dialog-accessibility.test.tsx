// @vitest-environment jsdom
import * as React from 'react'
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { MaterializeDialog } from '@/components/assets/materialize-dialog'
import { MergeDialog } from '@/components/branches/merge-dialog'

const branchApi = vi.hoisted(() => ({
  getBranchesPage: vi.fn(),
}))

vi.mock('@/lib/data/api/branches', async (importOriginal) => ({
  ...(await importOriginal()),
  getBranchesPage: branchApi.getBranchesPage,
}))

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const mainRef = {
  env: 'prod' as const,
  name: 'main',
  type: 'BRANCH' as const,
  hash: '1234567890abcdef',
  protected: true,
}

describe('current materialisation and signature dialogs', () => {
  it('renders the Materialize dialog with named controls and no axe violations', async () => {
    const user = userEvent.setup()
    branchApi.getBranchesPage.mockResolvedValue({
      env: 'prod',
      branches: [mainRef],
      tags: [],
    })
    function MaterializeHarness() {
      const [open, setOpen] = React.useState(false)
      return (
        <>
          <button onClick={() => setOpen(true)}>Open materialize dialog</button>
          <MaterializeDialog
            open={open}
            onClose={() => setOpen(false)}
            assetId="analytics.daily_revenue"
            env="prod"
            jobs={[]}
            modes={['latest', 'backfill', 'full']}
          />
        </>
      )
    }

    render(<MaterializeHarness />)
    const opener = screen.getByRole('button', {
      name: 'Open materialize dialog',
    })
    await user.click(opener)
    const dialog = await screen.findByRole('dialog', { name: 'Update now' })
    await waitFor(() => expect(branchApi.getBranchesPage).toHaveBeenCalled())
    await waitFor(() =>
      expect(dialog.contains(document.activeElement)).toBe(true),
    )
    expect(
      within(dialog).getByRole('radio', { name: /What’s new/ }),
    ).toBeTruthy()
    expect(
      within(dialog).getByRole('button', { name: 'Update now' }),
    ).toBeTruthy()
    await user.tab()
    expect(dialog.contains(document.activeElement)).toBe(true)
    const results = await axe(document.body)
    expect(results.violations).toHaveLength(0)
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(document.querySelector('[role="dialog"]')).toBeNull(),
    )
    expect(document.activeElement).toBe(opener)
  })

  it('updates the live tables, also when someone left a branch', async () => {
    branchApi.getBranchesPage.mockResolvedValue({
      env: 'prod',
      branches: [{ ...mainRef, name: 'prod-try', protected: false }, mainRef],
      tags: [],
    })
    const user = userEvent.setup()
    render(
      <MaterializeDialog
        open
        onClose={() => undefined}
        assetId="orders"
        env="prod"
        jobs={[]}
        modes={['latest', 'full']}
      />,
    )
    const on = () =>
      within(screen.getByRole('group', { name: 'Write to' })).getByRole(
        'button',
        { pressed: true },
      ).textContent
    await screen.findByRole('group', { name: 'Write to' })
    expect(on()).toBe('main')
    await user.click(screen.getByRole('radio', { name: /Everything again/ }))
    expect(on()).toBe('prod-try')
  })

  it('plans a run on the live tables when the project has no branches', async () => {
    branchApi.getBranchesPage.mockResolvedValue({
      env: 'prod',
      branches: [],
      tags: [],
    })
    render(
      <MaterializeDialog
        open
        onClose={() => undefined}
        assetId="orders"
        env="prod"
        jobs={[]}
        modes={['latest', 'backfill', 'full']}
      />,
    )
    await screen.findByText('The table everyone sees.')
    const plan = screen.getByRole('button', { name: 'See what will run' })
    expect((plan as HTMLButtonElement).disabled).toBe(false)
    expect(
      screen.queryByRole('button', { name: 'Make a branch to try it on' }),
    ).toBeNull()
  })

  it('renders the signature dialog with named controls and modal focus behavior', async () => {
    const user = userEvent.setup()
    function SignatureHarness() {
      const [open, setOpen] = React.useState(false)
      return (
        <>
          <button onClick={() => setOpen(true)}>Open signature dialog</button>
          <MergeDialog
            open={open}
            branch={{ ...mainRef, name: 'prod-feature', protected: false }}
            target={mainRef}
            busy={false}
            onClose={() => setOpen(false)}
            onChecks={() => undefined}
            onTrial={() => undefined}
            onMerge={() => undefined}
            onMessageChange={() => undefined}
          />
        </>
      )
    }

    render(<SignatureHarness />)
    const opener = screen.getByRole('button', { name: 'Open signature dialog' })
    await user.click(opener)

    const dialog = await screen.findByRole('dialog', {
      name: /Merge prod-feature into main/,
    })
    await waitFor(() =>
      expect(dialog.contains(document.activeElement)).toBe(true),
    )
    expect(
      within(dialog).getByRole('textbox', {
        name: 'What changes, and why?',
      }),
    ).toBeTruthy()
    expect(
      within(dialog).getByRole('button', { name: 'Sign and merge' }),
    ).toBeTruthy()
    await user.tab()
    expect(dialog.contains(document.activeElement)).toBe(true)
    const results = await axe(document.body)
    expect(results.violations).toHaveLength(0)
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(document.querySelector('[role="dialog"]')).toBeNull(),
    )
    expect(document.activeElement).toBe(opener)
  })
})
