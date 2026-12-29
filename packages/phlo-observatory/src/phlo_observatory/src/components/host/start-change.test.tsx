// @vitest-environment jsdom
/** Checks that a larger change is asked about first, and then left to the bar. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { StartChange } from './start-change'

const api = vi.hoisted(() => ({ askHost: vi.fn(), navigate: vi.fn() }))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  askHost: api.askHost,
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useNavigate: () => api.navigate,
}))

const change = {
  kind: 'services.restart',
  details: { services: ['trino'] },
  title: 'Restart trino',
  changes: ['trino stops and starts again.'],
  stays: ['Your data.'],
  command: 'phlo services restart --service trino',
  action: 'Restart it',
}
const show = (props: object = {}) => {
  const onClose = vi.fn()
  render(
    <StartChange
      env="prod"
      change={change}
      helperRuns
      onClose={onClose}
      {...props}
    />,
  )
  return onClose
}
const agree = () =>
  userEvent.click(screen.getByRole('button', { name: 'Restart it' }))

beforeEach(() => vi.resetAllMocks())
afterEach(cleanup)

it('says what changes and what stays, and closes once it goes on', async () => {
  api.askHost.mockResolvedValue({ ...change, id: 'j1' })
  const onClose = show()
  expect(screen.getByText('trino stops and starts again.')).toBeTruthy()
  expect(screen.getByText('Your data.')).toBeTruthy()
  expect(api.askHost).not.toHaveBeenCalled()
  await agree()
  await waitFor(() => expect(onClose).toHaveBeenCalledOnce())
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: 'prod', kind: change.kind, details: change.details },
  })
  expect(api.navigate).not.toHaveBeenCalled()
})

it('goes to the page of what stops everything', async () => {
  api.askHost.mockResolvedValue({
    id: 'j1',
    kind: 'upgrades.apply',
    details: {},
  })
  show()
  await agree()
  await waitFor(() =>
    expect(api.navigate).toHaveBeenCalledWith({
      to: '/work/j1',
      search: { env: 'prod' },
    }),
  )
})

it('stays open and says why when nothing started', async () => {
  api.askHost.mockRejectedValue(new Error('Another change goes on.'))
  const onClose = show()
  await agree()
  await screen.findByText(/Another change goes on/)
  expect(onClose).not.toHaveBeenCalled()
})

it('gives only the command when nothing takes requests', () => {
  show({ helperRuns: false })
  expect(
    screen.getByRole<HTMLButtonElement>('button', { name: 'Restart it' })
      .disabled,
  ).toBe(true)
  expect(screen.getByText(`uv run ${change.command}`)).toBeTruthy()
})
