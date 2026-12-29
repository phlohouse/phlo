// @vitest-environment jsdom
/** Checks that the dialog only offers checks that can run, and saves them where that is possible. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { AddAuditDialog, boundsProblem } from './add-audit-dialog'

const api = vi.hoisted(() => ({
  createAuditProposal: vi.fn(),
  testAuditProposal: vi.fn(),
  saveAuditProposal: vi.fn(),
  publishAuditProposal: vi.fn(),
}))
vi.mock('@/lib/data/api/assets', () => api)
vi.mock('@tanstack/react-router', () => ({
  useRouter: () => ({ invalidate: vi.fn() }),
}))
afterEach(cleanup)

it('tries a check that fits the column, and saves it in the project', async () => {
  const user = userEvent.setup()
  const proposal = {
    proposal_id: 'a'.repeat(32),
    file_path: 'domains/sales_not_null_item/checks/sales_not_null_item.py',
    source: 'the source',
    can_save: true,
    can_open_pull_request: false,
  }
  api.createAuditProposal.mockResolvedValue(proposal)
  api.testAuditProposal.mockResolvedValue({
    rows_checked: 100,
    sampled: true,
    passed: true,
    results: [],
  })
  api.saveAuditProposal.mockResolvedValue({ file_path: proposal.file_path })
  render(
    <AddAuditDialog
      open
      onClose={() => undefined}
      assetId="sales"
      env="prod"
      columns={[
        { name: '_phlo_run_id', type: 'varchar' },
        { name: 'item', type: 'varchar' },
      ]}
    />,
  )
  expect(screen.queryByText('It is between two numbers')).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Try it' }))
  expect(api.createAuditProposal.mock.calls[0]?.[0].data).toMatchObject({
    check_name: 'not_null_item',
    rules: [{ kind: 'not_null', column: 'item' }],
  })
  await screen.findByText(/Every row passes, of the first 100 rows/)
  expect(
    screen.queryByRole('button', { name: 'Open a pull request' }),
  ).toBeNull()
  await user.click(screen.getByRole('button', { name: 'Save the check' }))
  await screen.findByText(proposal.file_path)
})

it('says what is wrong with two numbers', () => {
  expect(boundsProblem('', '5')).toMatch(/Fill in/)
  expect(boundsProblem('6', '5')).toMatch(/above/)
  expect(boundsProblem('-1', '5')).toBeNull()
})
