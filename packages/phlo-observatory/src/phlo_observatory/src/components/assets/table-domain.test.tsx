// @vitest-environment jsdom
/** Checks that someone can say which domain a table is in, where that shows. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { page } from '@/lib/table.fixture'
import { TableDomain } from './table-domain'

const fakes = vi.hoisted(() => ({ save: vi.fn(), allowed: { value: true } }))
vi.mock('@/lib/data/api/assistant', async (original) => ({
  ...(await original()),
  saveDescriptions: fakes.save,
}))
vi.mock('@/lib/data/api/tables', async (original) => ({
  ...(await original()),
  getTables: () => Promise.resolve(page()),
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: fakes.allowed.value, reason: null }),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate: vi.fn() }),
}))

beforeEach(() => {
  vi.resetAllMocks()
  fakes.allowed.value = true
  fakes.save.mockResolvedValue({ change: 'c-1', state: 'live' })
})
afterEach(cleanup)

const show = (domain: string | null, said = false) =>
  render(
    <TableDomain env="prod" table="dlt_entries" domain={domain} said={said} />,
  )
const press = (name: string) =>
  userEvent.click(screen.getByRole('button', { name }))
const saved = () => fakes.save.mock.lastCall?.[0].data

it('changes the domain that phlo found', async () => {
  show('Raw things')
  await press('Change the domain of dlt_entries')
  expect(await axe(document.body)).toHaveProperty('violations', [])
  await waitFor(() =>
    expect(document.querySelector('option[value="Finance"]')).toBeTruthy(),
  )
  expect(screen.queryByRole('button', { name: 'Let phlo find it' })).toBeNull()
  const input = screen.getByLabelText('Domain')
  await userEvent.clear(input)
  await userEvent.type(input, 'Diabetes{Enter}')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(saved()).toEqual({
    env: 'prod',
    asset_id: 'dlt_entries',
    domain: 'Diabetes',
  })
})

it('takes back what a person said', async () => {
  show('Diabetes', true)
  await press('Change the domain of dlt_entries')
  await press('Let phlo find it')
  await waitFor(() => expect(saved()).toMatchObject({ domain: '' }))
})

it('says when a table has none, and offers a change only to those who may', () => {
  show(null)
  expect(screen.getByRole('button', { name: 'Choose one' })).toBeTruthy()
  cleanup()
  fakes.allowed.value = false
  show(null)
  expect(screen.getByText('None')).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})
