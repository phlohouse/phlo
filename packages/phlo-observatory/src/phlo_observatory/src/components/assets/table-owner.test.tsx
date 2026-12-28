// @vitest-environment jsdom
/** Checks that someone can name who looks after a table, where that shows. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { page } from '@/lib/table.fixture'
import { TableOwner } from './table-owner'
import type * as React from 'react'

const fakes = vi.hoisted(() => ({
  save: vi.fn(),
  invalidate: vi.fn(),
  allowed: { value: true },
}))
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
  useRouter: () => ({ invalidate: fakes.invalidate }),
  getRouteApi: () => ({
    useLoaderData: () => ({ me: { subject: 'u-1', email: 'ada@shop.test' } }),
  }),
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

beforeEach(() => {
  vi.resetAllMocks()
  fakes.allowed.value = true
})
afterEach(cleanup)

const show = (owner: string | null = null) =>
  render(<TableOwner env="prod" table="dlt_orders" owner={owner} />)
const press = (name: string) =>
  userEvent.click(screen.getByRole('button', { name }))
const saved = () => fakes.save.mock.lastCall?.[0].data

it('names a team, and closes once it is live', async () => {
  fakes.save.mockResolvedValue({ change: 'c-1', state: 'live' })
  show()
  await press('Choose an owner')
  expect(await axe(document.body)).toHaveProperty('violations', [])
  await waitFor(() =>
    expect(document.querySelector('option[value="finance"]')).toBeTruthy(),
  )
  await userEvent.type(screen.getByLabelText('Owner'), ' finance {Enter}')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
  expect(saved()).toEqual({
    env: 'prod',
    asset_id: 'dlt_orders',
    owner: 'finance',
    columns: {},
  })
  expect(fakes.invalidate).toHaveBeenCalledOnce()
})

it('says when it waits for a review', async () => {
  fakes.save.mockResolvedValue({ change: 'c-1', state: 'waits_for_review' })
  show('sales')
  await press('Change the owner of dlt_orders')
  await press('Me')
  await press('Save')
  expect(await screen.findByText(/once someone approved it/)).toBeTruthy()
  expect(saved()).toMatchObject({ owner: 'ada@shop.test' })
  await press('Close')
  await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
})

it('keeps what was typed when it cannot be saved', async () => {
  fakes.save.mockRejectedValue(new Error('It is set in the code.'))
  show('sales')
  await press('Change the owner of dlt_orders')
  await press('Take the owner off')
  expect(await screen.findByText('It is set in the code.')).toBeTruthy()
  expect(saved()).toMatchObject({ owner: '' })
  expect(screen.getByLabelText('Owner')).toHaveProperty('value', 'sales')
})

it('offers nothing to someone who may not change the project', () => {
  fakes.allowed.value = false
  show()
  expect(screen.getByText('Nobody yet')).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})
