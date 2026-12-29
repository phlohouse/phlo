// @vitest-environment jsdom
/** Checks the bar at the bottom of every page: when it is there, and what someone can do in it. */
import {
  act,
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { forgetReads } from '@/lib/use-read'
import { lookAtWork } from '@/lib/use-work'
import { going, jobItem, later, now, start } from '@/lib/work.fixture'
import { WorkBar } from './bar'
import type * as React from 'react'
import type { HostJob } from '@/lib/data/api/host'
import type { WorkItem } from '@/lib/data/api/work'

const api = vi.hoisted(() => ({
  getWork: vi.fn(),
  askHost: vi.fn(),
  getHostJob: vi.fn(),
  stopHostJob: vi.fn(),
}))
const pages = vi.hoisted(() => ({
  open: ['/assets?env=prod'],
  readAgain: vi.fn(),
}))
vi.mock('@/lib/data/api/work', () => ({ getWork: api.getWork }))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  askHost: api.askHost,
  getHostJob: api.getHostJob,
  stopHostJob: api.stopHostJob,
}))
vi.mock('@/lib/panes/context', async (original) => ({
  ...(await original()),
  useOpenPaths: () => pages.open,
  useReadAgain: () => pages.readAgain,
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  Link: ({ children, to }: { children: React.ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
  useNavigate: () => vi.fn(),
  useRouterState: () => undefined,
}))

let env = 0
/** Each test has a lakehouse of its own, since the browser keeps what it has shown. */
const show = (...items: Array<WorkItem>) => {
  env += 1
  localStorage.setItem(
    `phlo:work-seen:prod${env}`,
    JSON.stringify({ since: start, ids: [] }),
  )
  goesOn(...items)
  return render(<WorkBar env={`prod${env}`} />)
}
const goesOn = (...items: Array<WorkItem>) =>
  api.getWork.mockResolvedValue({
    env: 'prod',
    observed_at: items.some((item) => !item.over) ? now : later,
    helper: { running: true, version: null },
    runs_known: true,
    items,
  })
const look = (...items: Array<WorkItem>) => {
  goesOn(...items)
  act(() => lookAtWork())
}
const over = (state: HostJob['state'], more: Partial<HostJob> = {}) =>
  jobItem({ state, finished_at: later, going: null, ...more })
const bar = () => screen.findByRole('region', { name: 'What is going on' })

beforeEach(() => {
  vi.resetAllMocks()
  pages.open = ['/assets?env=prod']
  forgetReads()
})
afterEach(cleanup)

it('is not there when nothing goes on', async () => {
  show()
  await waitFor(() => expect(api.getWork).toHaveBeenCalled())
  expect(screen.queryByRole('region')).toBeNull()
})

it('says what goes on, and reads the pages again once it is over', async () => {
  show(jobItem())
  const shown = within(await bar())
  expect(shown.getByRole('status').textContent).toBe('Backing up the lakehouse')
  expect(shown.getByText(/^Copy settings, 2 of 3\./)).toBeTruthy()
  expect(shown.queryByRole('button', { name: 'Close' })).toBeNull()
  expect((await axe(await bar())).violations).toEqual([])
  expect(pages.readAgain).not.toHaveBeenCalled()

  look(over('done'))
  await screen.findByText('The lakehouse is backed up')
  expect(pages.readAgain).toHaveBeenCalledOnce()
  await userEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('region')).toBeNull()
})

it('opens for its steps and what it says', async () => {
  const item = jobItem()
  api.getHostJob.mockResolvedValue({ ...item.job, lines: ['copied 7 tables'] })
  show(item)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Show more of it' }),
  )
  const steps = within(await screen.findByRole('list', { name: 'Steps' }))
  expect(steps.getAllByRole('listitem')).toHaveLength(3)
  expect(screen.getByText('copied 7 tables')).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Make it small' }))
  expect(screen.queryByRole('list', { name: 'Steps' })).toBeNull()
})

it('asks before it stops something', async () => {
  show(jobItem())
  await userEvent.click(await screen.findByRole('button', { name: 'Stop' }))
  expect(
    screen.getByText(/The copy that is being made is thrown away/),
  ).toBeTruthy()
  expect(api.stopHostJob).not.toHaveBeenCalled()
  await userEvent.click(screen.getByRole('button', { name: 'Stop it' }))
  expect(api.stopHostJob).toHaveBeenCalledWith({
    data: { env: `prod${env}`, id: 'j1' },
  })
  cleanup()
  show(jobItem({ going: going({ can_stop: false }) }))
  await bar()
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
})

it('says that it goes on while the pages are away', async () => {
  show(jobItem())
  await bar()
  api.getWork.mockRejectedValue(new Error('gone'))
  act(() => lookAtWork())
  await screen.findByText(/lost sight of it for a moment/)
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  expect(pages.readAgain).not.toHaveBeenCalled()
})

it('says why something failed, and does it once more', async () => {
  show(over('failed', { said: 'no room left' }))
  await screen.findByText('No room left')
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: `prod${env}`, kind: 'backups.create', details: {} },
  })
})

it('has a line for each when several go on', async () => {
  const restart = jobItem({
    id: 'j2',
    kind: 'services.restart',
    details: { services: ['trino'] },
  })
  api.getHostJob.mockResolvedValue({ ...restart.job, lines: [] })
  const theirs = over('done', { id: 'j4', kind: 'storage.tidy' })
  show(jobItem(), restart, over('done', { id: 'j3', kind: 'backups.check' }), {
    ...theirs,
    mine: false,
  })
  const shown = within(await bar())
  expect(shown.getByRole('status').textContent).toBe('2 going on')
  await userEvent.click(shown.getByRole('button', { name: /Restarting trino/ }))
  const lines = within(
    await screen.findByRole('list', { name: 'What is going on' }),
  )
  expect(lines.getAllByRole('listitem')).toHaveLength(2)
  expect(screen.getByText('The backup is whole')).toBeTruthy()
  // What someone else did is theirs to look at.
  expect(screen.queryByText('The tables are tidy')).toBeNull()
})

it('leaves the result to the page of it', async () => {
  pages.open = ['/work/j1?env=prod']
  show(jobItem())
  await bar()
  expect(screen.queryByRole('link', { name: 'Open its page' })).toBeNull()
  look(over('done'))
  await waitFor(() => expect(screen.queryByRole('region')).toBeNull())
})
