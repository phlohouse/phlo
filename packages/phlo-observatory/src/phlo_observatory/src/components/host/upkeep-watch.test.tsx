// @vitest-environment jsdom
/** Checks what is asked for when someone lets phlo act on problems by itself. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { forgetReads } from '@/lib/use-read'
import { WatchOff, WatchSettings } from './upkeep-watch'
import type { UpkeepWatch } from '@/lib/data/api/upkeep'

const api = vi.hoisted(() => ({
  askHost: vi.fn(),
  getHostJob: vi.fn(),
  getTrackers: vi.fn(),
  getPlaces: vi.fn(),
}))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  askHost: api.askHost,
  getHostJob: api.getHostJob,
}))
vi.mock('@/lib/data/api/issues', async (original) => ({
  ...(await original()),
  getTrackers: api.getTrackers,
  getPlaces: api.getPlaces,
}))

vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
  useRouterState: () => 1,
}))

const watch = (name: string, more: Partial<UpkeepWatch> = {}): UpkeepWatch => ({
  name,
  title: 'About problems',
  about: 'It does something about problems.',
  when: null,
  settings: null,
  lacks: null,
  last: null,
  ...more,
})
const none = {
  after_minutes: null,
  after_hours: null,
  most_a_day: null,
  tracker: null,
  place: null,
}
const props = {
  env: 'prod' as const,
  helperRuns: true,
  onClose: vi.fn(),
  onDone: vi.fn(),
}
const agree = async (name: string) => {
  await userEvent.click(await screen.findByRole('button', { name }))
  return api.askHost.mock.calls.at(-1)?.[0].data
}

beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
  api.askHost.mockResolvedValue({
    id: 'a'.repeat(32),
    state: 'waiting',
    said: null,
    lines: [],
  })
  api.getTrackers.mockResolvedValue({
    items: [
      {
        name: 'github',
        title: 'GitHub',
        readers: 'Everyone with the repository reads it.',
        needs: null,
        missing_secrets: [],
      },
    ],
  })
  api.getPlaces.mockResolvedValue({
    items: [
      { id: 'acme/website', label: 'acme/website' },
      { id: 'acme/shop', label: 'acme/shop' },
    ],
  })
})
afterEach(cleanup)

it('has Flo look with the numbers that someone fills in', async () => {
  render(<WatchSettings watch={watch('look-into')} {...props} />)
  const wait = screen.getByLabelText('Minutes to wait first')
  fireEvent.change(wait, { target: { value: '' } })
  expect(
    screen.getByRole('button', { name: 'Turn it on' }).hasAttribute('disabled'),
  ).toBe(true)
  fireEvent.change(wait, { target: { value: '30' } })
  expect(await agree('Turn it on')).toMatchObject({
    kind: 'upkeep.watch',
    details: { job: 'look-into', on: true, after: 30, most: 5 },
  })
})

it('keeps where issues went until someone picks another place', async () => {
  const settings = {
    ...none,
    after_hours: 48,
    most_a_day: 2,
    tracker: 'github',
    place: 'acme/shop',
  }
  const now = watch('make-issues', { when: 'after 48 hours', settings })
  render(<WatchSettings watch={now} {...props} />)
  await screen.findByText('Everyone with the repository reads it.')
  expect(await agree('Change it')).toMatchObject({
    details: {
      job: 'make-issues',
      on: true,
      after: 48,
      most: 2,
      tracker: 'github',
      place: 'acme/shop',
    },
  })
})

it('turns one off', async () => {
  render(<WatchOff watch={watch('close-issues', { when: 'On' })} {...props} />)
  expect(await agree('Turn it off')).toMatchObject({
    details: { job: 'close-issues', on: false },
  })
})
