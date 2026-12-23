// @vitest-environment jsdom
/** Checks that alerts are turned on with the address someone filled in, and off again. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { AlertsSetting } from './alerts'
import type { Alerts } from '@/lib/data/api/host'

const api = vi.hoisted(() => ({ askHost: vi.fn(), getHostJob: vi.fn() }))
vi.mock('@/lib/data/api/host', async (original) => ({
  ...(await original()),
  ...api,
}))
vi.mock('@tanstack/react-router', () => ({
  useRouter: () => ({ invalidate: vi.fn() }),
}))

const off: Alerts = { on: false, to: null, by_hand: false }
const show = (alerts: Alerts | null) =>
  render(<AlertsSetting env="prod" alerts={alerts} helperRuns />)

beforeEach(() => {
  vi.resetAllMocks()
  api.askHost.mockResolvedValue({ id: 'a', state: 'waiting', said: null })
})
afterEach(cleanup)

it('turns alerts on only once the address makes sense', async () => {
  show(off)
  await userEvent.click(screen.getByRole('button', { name: /Tell me by/ }))
  const go = screen.getByRole('button', { name: /Send the test/ })
  expect(go).toHaveProperty('disabled', true)
  expect((await axe(screen.getByRole('dialog'))).violations).toEqual([])
  const url = 'https://hooks.slack.com/services/T/B/x'
  await userEvent.type(screen.getByLabelText(/webhook/), url)
  await userEvent.click(go)
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: 'prod', kind: 'alerts.on', details: { url } },
  })
})

it('says where alerts go and turns them off', async () => {
  show({ on: true, to: 'https://hooks.slack.com', by_hand: false })
  expect(screen.getByText(/hooks.slack.com/)).toBeTruthy()
  await userEvent.click(screen.getByRole('button', { name: 'Turn alerts off' }))
  await userEvent.click(
    screen.getAllByRole('button', { name: 'Turn alerts off' }).at(-1)!,
  )
  expect(api.askHost).toHaveBeenCalledWith({
    data: { env: 'prod', kind: 'alerts.off', details: {} },
  })
})

it('leaves an address written by hand alone, and asks nothing of others', () => {
  show({ on: true, to: null, by_hand: true })
  expect(screen.queryByRole('button', { name: 'Turn alerts off' })).toBeNull()
  cleanup()
  show(null)
  expect(screen.queryByRole('button')).toBeNull()
})
