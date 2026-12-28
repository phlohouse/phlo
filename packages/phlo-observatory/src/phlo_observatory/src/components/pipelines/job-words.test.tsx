// @vitest-environment jsdom
/** Checks that someone can name a job, and that every page then calls it that. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { forgetReads } from '@/lib/use-read'
import { JobName, JobNamesProvider, quotedName } from './job-name'
import { JobWords } from './job-words'
import type * as React from 'react'

const daily = 'schedule_0_6_*_*_*'
const fakes = vi.hoisted(() => ({
  save: vi.fn(),
  names: vi.fn(),
  invalidate: vi.fn(),
  allowed: { value: true },
}))
vi.mock('@/lib/data/api/pipelines', async (original) => ({
  ...(await original()),
  saveJobWords: fakes.save,
  getJobNames: fakes.names,
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: fakes.allowed.value, reason: null }),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate: fakes.invalidate }),
  useRouterState: () => undefined,
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
  fakes.allowed.value = true
  fakes.save.mockResolvedValue({ change: 'c-1', state: 'live' })
  fakes.names.mockResolvedValue({ [daily]: 'orders, every day at 06:00' })
})
afterEach(cleanup)

const job = {
  id: daily,
  name: 'orders, every day at 06:00',
  named: false,
  description: 'Builds orders every day at 06:00 (UTC).' as string | null,
  described: false,
  repository_name: 'phlo',
  domain: null,
  owners: [],
  source: null,
  feeds_batch_release: false,
  selected_assets: [],
  turned_off: [],
}
const show = (more: Partial<typeof job> = {}) =>
  render(
    <JobNamesProvider env="prod">
      <p>
        <JobName id={daily} />, <JobName id="tidy" />
      </p>
      <JobWords env="prod" job={{ ...job, ...more }} />
    </JobNamesProvider>,
  )
const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole('button', { name }))
const saved = () => fakes.save.mock.lastCall?.[0].data

it('gives a job a name, and the pages say it at once', async () => {
  show()
  expect(
    await screen.findByText('orders, every day at 06:00, tidy'),
  ).toBeTruthy()
  await press(/^Change the name/)
  expect(await axe(document.body)).toHaveProperty('violations', [])
  // phlo's own words are shown, and are nobody's to edit.
  expect(screen.getByLabelText('Name')).toMatchObject({
    value: '',
    placeholder: job.name,
  })
  expect(screen.queryByRole('button', { name: /own words/ })).toBeNull()
  fakes.names.mockResolvedValue({ [daily]: 'Nightly load' })
  await userEvent.type(screen.getByLabelText('Name'), ' Nightly load {Enter}')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(saved()).toEqual({ env: 'prod', job_id: daily, name: 'Nightly load' })
  expect(await screen.findByText('Nightly load, tidy')).toBeTruthy()
})

it('goes back to what phlo says', async () => {
  show({ name: 'Nightly load', named: true })
  await press(/^Change the name/)
  await press('Use phlo’s own words')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(saved()).toEqual({ env: 'prod', job_id: daily, name: '' })
})

it('says what a job does without touching its name', async () => {
  show({ name: 'Nightly load', named: true })
  await press(/^Change the name/)
  await userEvent.type(screen.getByLabelText('What it does'), 'For finance.')
  await press('Save')
  expect(saved()).toEqual({
    env: 'prod',
    job_id: daily,
    description: 'For finance.',
  })
})

it('offers nothing to someone who may not change the project', () => {
  fakes.allowed.value = false
  show()
  expect(screen.queryByRole('button')).toBeNull()
})

it('sets a name of several words apart in a sentence', () => {
  expect([quotedName('tidy'), quotedName('Nightly load')]).toEqual([
    'tidy',
    '“Nightly load”',
  ])
})
