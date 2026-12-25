// @vitest-environment jsdom
/** Checks that a shown command runs for who may, asks first where it changes something, and shows its answer. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { CommandLine, CommandsIn } from './command-line'
import { RunsProvider } from './runs'

const api = vi.hoisted(() => ({
  askHost: vi.fn(),
  getHostJob: vi.fn(),
  startHelper: vi.fn(),
}))
const shell = vi.hoisted(() => ({
  access: null as object | null,
  look: vi.fn(),
  invalidate: vi.fn(),
}))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@tanstack/react-router', () => ({
  useRouter: () => ({ invalidate: shell.invalidate }),
}))
vi.mock('@/components/terminal/terminals', () => ({
  useTerminals: () => shell,
}))

const job = { id: 'a'.repeat(32), state: 'waiting', said: null, lines: [] }
const show = (command: string, onRun?: (() => void) | null) =>
  render(
    <RunsProvider env="prod">
      <CommandLine command={command} onRun={onRun} />
    </RunsProvider>,
  )
const run = () => screen.queryByRole('button', { name: 'Run it' })

beforeEach(() => {
  vi.resetAllMocks()
  shell.access = { on: false, can_start_helper: true }
  api.askHost.mockResolvedValue(job)
})
afterEach(cleanup)

it('runs what only looks at once, and offers what it says to do next', async () => {
  api.getHostJob.mockResolvedValue({
    ...job,
    state: 'done',
    lines: ['It is late.', 'See phlo logs --run 4e09d3ba'],
  })
  show('phlo why orders')
  await userEvent.click(run()!)
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: 'prod', kind: 'runs.why', details: { subject: 'orders' } },
  })
  await screen.findByText(/It is late/, {}, { timeout: 5000 })
  expect(screen.getByText('uv run phlo logs --run 4e09d3ba')).toBeTruthy()
  expect((await axe(screen.getByRole('dialog'))).violations).toEqual([])
  await userEvent.click(run()!)
  expect(api.askHost).toHaveBeenLastCalledWith({
    data: { env: 'prod', kind: 'runs.log', details: { run: '4e09d3ba' } },
  })
})

it('says what a command changes before it runs', async () => {
  show('phlo storage clear computer:images')
  await userEvent.click(run()!)
  expect(screen.getByText('You cannot undo this.')).toBeTruthy()
  expect(api.askHost).not.toHaveBeenCalled()
  await userEvent.click(run()!)
  expect(api.askHost).toHaveBeenCalledOnce()
})

it('has no Run for who may not, or for a command it does not know', () => {
  show('phlo secrets export')
  expect(run()).toBeNull()
  cleanup()
  shell.access = null
  show('phlo why orders')
  expect(run()).toBeNull()
  expect(screen.getByRole('button', { name: 'Copy the command' })).toBeTruthy()
})

it('shows a password only where nobody at another computer can open the page', async () => {
  shell.access = { on: false, not_from_here: 'Others can reach observatory.' }
  show('phlo secrets get TOKEN')
  expect(run()).toBeNull()
  cleanup()
  shell.access = { on: false, not_from_here: null }
  api.getHostJob.mockResolvedValue({ ...job, state: 'done', lines: ['s3cret'] })
  show('phlo secrets get TOKEN')
  await userEvent.click(run()!)
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: 'prod', kind: 'secrets.show', details: { name: 'TOKEN' } },
  })
  await screen.findByText('s3cret', {}, { timeout: 5000 })
  expect(screen.getByRole('button', { name: 'Copy the value' })).toBeTruthy()
})

it('looks again at who may have a terminal after one is turned on', async () => {
  shell.access = { on: false, not_from_here: null }
  api.getHostJob.mockResolvedValue({ ...job, state: 'done' })
  show('phlo settings set terminal.enabled=true')
  await userEvent.click(run()!)
  expect(screen.getByText(/can then open a shell/)).toBeTruthy()
  await userEvent.click(run()!)
  await vi.waitFor(() => expect(shell.look).toHaveBeenCalled(), 5000)
})

it('starts the helper where it can, and says why it did not start', async () => {
  api.startHelper.mockRejectedValueOnce(new Error('It is turned off.'))
  show('phlo helper start')
  await userEvent.click(run()!)
  await screen.findByText('It is turned off.')
  expect(shell.invalidate).not.toHaveBeenCalled()
  await userEvent.click(run()!)
  await vi.waitFor(() => expect(shell.invalidate).toHaveBeenCalledOnce())
  expect(screen.queryByText('It is turned off.')).toBeNull()
  cleanup()
  shell.access = { on: false, can_start_helper: false }
  show('phlo helper start')
  expect(run()).toBeNull()
})

it('does what the page does, when the page says how', async () => {
  const onRun = vi.fn()
  show('phlo backup create', onRun)
  await userEvent.click(run()!)
  expect(onRun).toHaveBeenCalledOnce()
  cleanup()
  show('phlo backup create', null)
  expect(run()).toHaveProperty('disabled', true)
})

it('offers the commands that some text names, for who may run them', () => {
  const text = 'Kernels are missing. Add them with: phlo services add notebooks'
  const page = () => (
    <RunsProvider env="prod">
      <CommandsIn text={text} />
    </RunsProvider>
  )
  const { rerender } = render(page())
  expect(screen.getByText('uv run phlo services add notebooks')).toBeTruthy()
  shell.access = null
  rerender(page())
  expect(screen.queryByText('uv run phlo services add notebooks')).toBeNull()
})
