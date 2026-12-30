// @vitest-environment jsdom
/** Checks that alerts are turned on with the address someone filled in, and off again. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { alertPlaces } from '@/lib/alert-places.fixture'
import { forgetReads } from '@/lib/use-read'
import { AlertsSetting } from './alerts'
import type { Alerts } from '@/lib/data/api/host'

const api = vi.hoisted(() => ({
  askHost: vi.fn(),
  getHostJob: vi.fn(),
  getAlertPlaces: vi.fn(),
}))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@tanstack/react-router', () => ({
  useRouter: () => ({ invalidate: vi.fn() }),
  useRouterState: () => 0,
}))

const off: Alerts = {
  on: false,
  to: null,
  by_hand: false,
  away: false,
  observatory: false,
}
const seen = (
  places: typeof alertPlaces | null,
  said: string | null = null,
) => ({
  helper: { running: true, seen_at: null },
  seen_at: null,
  looking: false,
  said,
  result: places && { places },
})
const show = (alerts: Alerts | null) =>
  render(<AlertsSetting env="prod" alerts={alerts} helperRuns />)

beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
  api.getAlertPlaces.mockResolvedValue(seen(alertPlaces))
  api.askHost.mockResolvedValue({ id: 'a', state: 'waiting', said: null })
})
afterEach(cleanup)

const start = () =>
  userEvent.click(
    screen.getByRole('button', { name: 'Tell me when something goes wrong' }),
  )
const choose = async (place: string) => {
  await userEvent.click(await screen.findByRole('combobox', { name: 'Where' }))
  await userEvent.click(await screen.findByRole('option', { name: place }))
}

it('shows alerts in Observatory without asking for anything', async () => {
  show(off)
  await start()
  expect(await screen.findByText(/Nothing restarts/)).toBeTruthy()
  expect((await axe(screen.getByRole('dialog'))).violations).toEqual([])
  await userEvent.click(screen.getByRole('button', { name: 'Turn it on' }))
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: 'prod', kind: 'alerts.observatory.on', details: {} },
  })
})

it('offers only the places that alerts do not go to yet', async () => {
  show({ ...off, on: true, observatory: true })
  await userEvent.click(screen.getByRole('button', { name: /somewhere else/ }))
  await userEvent.click(await screen.findByRole('combobox', { name: 'Where' }))
  expect(
    (await screen.findAllByRole('option')).map((option) => option.textContent),
  ).toEqual(['Email', 'A carrier pigeon'])
})

it('asks what a package needs for its place, and sends that only', async () => {
  show(off)
  await start()
  await choose('A carrier pigeon')
  const go = screen.getByRole('button', { name: /Send the test/ })
  expect(go).toHaveProperty('disabled', true)
  expect((await axe(screen.getByRole('dialog'))).violations).toEqual([])
  expect(
    screen.getByRole('link', { name: 'How to get it' }).getAttribute('href'),
  ).toBe('https://pigeons.example.com')
  await userEvent.type(screen.getByLabelText('Its loft'), 'https://a.b/key')
  expect(screen.getByRole('dialog').textContent).not.toContain('a.b/key')
  await userEvent.click(go)
  expect(api.askHost).toHaveBeenCalledWith({
    data: {
      env: 'prod',
      kind: 'alerts.on',
      details: {
        place: 'carrier-pigeon',
        values: JSON.stringify({ loft: 'https://a.b/key' }),
      },
    },
  })
})

it('keeps the place that was picked when alerts turn out to go there', async () => {
  const page = show(off)
  await start()
  await choose('A carrier pigeon')
  page.rerender(
    <AlertsSetting
      env="prod"
      alerts={{ ...off, on: true, away: true }}
      helperRuns
    />,
  )
  expect(screen.getByLabelText('Its loft')).toBeTruthy()
})

it('says so when nothing installed can send alerts, or nobody can tell', async () => {
  api.getAlertPlaces.mockResolvedValue(seen([]))
  show(off)
  await start()
  expect(await screen.findByText(/Nothing that is installed/)).toBeTruthy()
  expect(screen.getByRole('button', { name: /Send the test/ })).toHaveProperty(
    'disabled',
    true,
  )
  cleanup()
  forgetReads()
  api.getAlertPlaces.mockResolvedValue(seen(null, 'No such command.'))
  show(off)
  await start()
  expect(await screen.findByText(/No such command/)).toBeTruthy()
})

it('says where alerts go and turns off each place on its own', async () => {
  show({
    ...off,
    on: true,
    to: 'https://hooks.slack.com',
    away: true,
    observatory: true,
  })
  expect(screen.getByText(/hooks.slack.com/)).toBeTruthy()
  expect(screen.getByText(/behind the bell/)).toBeTruthy()
  for (const [button, kind] of [
    ['Stop sending them', 'alerts.address.off'],
    ['Stop showing them here', 'alerts.observatory.off'],
  ]) {
    await userEvent.click(screen.getByRole('button', { name: button }))
    const dialog = within(screen.getByRole('dialog'))
    await userEvent.click(dialog.getByRole('button', { name: /^Stop/ }))
    expect(api.askHost).toHaveBeenLastCalledWith({
      data: { env: 'prod', kind, details: {} },
    })
    await userEvent.click(dialog.getAllByRole('button', { name: 'Close' })[0])
  }
})

it('leaves an address written by hand alone, and asks nothing of others', () => {
  show({ ...off, on: true, away: true, by_hand: true })
  expect(screen.queryByRole('button', { name: /^Stop/ })).toBeNull()
  expect(screen.queryByRole('button', { name: /^Tell me/ })).toBeNull()
  cleanup()
  show(null)
  expect(screen.queryByRole('button')).toBeNull()
})
