// @vitest-environment jsdom
/** Checks that a change says what it does first, and is followed to its end. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { HostChangeDialog } from './change-dialog'
import type { HostChange } from './change-dialog'

const api = vi.hoisted(() => ({ askHost: vi.fn(), getHostJob: vi.fn() }))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  ...api,
}))

const change: HostChange = {
  kind: 'services.restart',
  details: { services: ['trino'] },
  title: 'Restart trino',
  changes: ['trino stops and starts again.'],
  stays: ['Your data.'],
  command: 'phlo services restart --service trino',
  action: 'Restart trino',
  doing: 'Restarting trino',
  done: 'trino is up again.',
}
const job = { id: 'a'.repeat(32), state: 'waiting', said: null, lines: [] }
const show = (props: object = {}) => {
  const seen = { onClose: vi.fn(), onDone: vi.fn() }
  render(
    <HostChangeDialog
      env="prod"
      change={change}
      helperRuns
      {...seen}
      {...props}
    />,
  )
  return seen
}

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true, advanceTimeDelta: 200 })
  vi.resetAllMocks()
  api.askHost.mockResolvedValue(job)
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it('says what changes and does nothing until someone agrees', async () => {
  show()
  expect(screen.getByText('trino stops and starts again.')).toBeTruthy()
  expect(screen.getByText('Your data.')).toBeTruthy()
  expect(screen.getByText(`uv run ${change.command}`)).toBeTruthy()
  expect(api.askHost).not.toHaveBeenCalled()
  vi.useRealTimers()
  expect((await axe(screen.getByRole('dialog'))).violations).toEqual([])
})

it('follows the change, also while the pages are away', async () => {
  api.getHostJob
    .mockResolvedValueOnce({ ...job, state: 'running', lines: ['Stopping'] })
    .mockRejectedValueOnce(new Error('away'))
    .mockResolvedValue({ ...job, state: 'done' })
  const { onDone } = show()
  await userEvent.click(screen.getByRole('button', { name: 'Restart trino' }))
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: 'prod', kind: change.kind, details: change.details },
  })
  await screen.findByText('Stopping', {}, { timeout: 5000 })
  await screen.findByText(/lost sight of it/, {}, { timeout: 5000 })
  await screen.findByText('trino is up again.', {}, { timeout: 5000 })
  expect(onDone).toHaveBeenCalledOnce()
  expect(screen.queryByRole('button', { name: /trino/ })).toBeNull()
})

it('marks the steps that are done, and the one it is at', async () => {
  api.getHostJob.mockResolvedValue({
    ...job,
    state: 'running',
    lines: ['Backing up', 'Stopping the services'],
  })
  show({ change: { ...change, inSteps: true } })
  await userEvent.click(screen.getByRole('button', { name: 'Restart trino' }))
  await screen.findByText('Backing up', {}, { timeout: 5000 })
  const marks = screen.getAllByRole('listitem').map((step) => {
    const mark = step.querySelector('[role=img]')
    return `${mark?.getAttribute('aria-label')}: ${step.textContent}`
  })
  expect(marks).toEqual([
    'Done: Backing up',
    'Going on now: Stopping the services',
  ])
})

it('says so when nobody is there to finish it', async () => {
  api.getHostJob.mockResolvedValue({
    ...job,
    state: 'running',
    left_alone: true,
  })
  show()
  await userEvent.click(screen.getByRole('button', { name: 'Restart trino' }))
  await screen.findByText(/stopped before this was/, {}, { timeout: 5000 })
  expect(screen.getByText('uv run phlo helper start')).toBeTruthy()
  expect(screen.queryByText(/It goes on/)).toBeNull()
})

it('says why it failed and lets someone try again', async () => {
  api.getHostJob.mockResolvedValue({
    ...job,
    state: 'failed',
    said: 'trino did not start.',
  })
  show()
  await userEvent.click(screen.getByRole('button', { name: 'Restart trino' }))
  await screen.findByText('Trino did not start.', {}, { timeout: 5000 })
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await waitFor(() => expect(api.askHost).toHaveBeenCalledTimes(2))
})

it('gives the command when nothing takes requests', () => {
  show({ helperRuns: false })
  expect(screen.getByText('uv run phlo helper start')).toBeTruthy()
  expect(screen.getByText(`uv run ${change.command}`)).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Restart trino' })).toHaveProperty(
    'disabled',
    true,
  )
})

it('goes back to what was filled in when that did not work', async () => {
  api.getHostJob.mockResolvedValue({ ...job, state: 'failed', said: 'No.' })
  show({ children: <input aria-label="Address" /> })
  await userEvent.click(screen.getByRole('button', { name: 'Restart trino' }))
  await userEvent.click(
    await screen.findByRole('button', { name: 'Change it' }),
  )
  expect(screen.getByLabelText('Address')).toBeTruthy()
  expect(api.askHost).toHaveBeenCalledTimes(1)
})
