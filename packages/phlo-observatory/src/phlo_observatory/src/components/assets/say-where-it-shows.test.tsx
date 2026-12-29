// @vitest-environment jsdom
/** Checks that a limit, a description and what happened can be said where they are missing. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import {
  IncidentOwner,
  WhatHappened,
} from '@/components/incidents/what-happened'
import { about, listed } from '@/lib/table.fixture'
import { LateAfterOf } from './late-after'
import { WhatItIs } from './said'
import type { IncidentRecord } from '@/lib/data/api/incidents'
import type { ListedTable, TableAbout } from '@/lib/data/api/tables'

const fakes = vi.hoisted(() => ({
  save: vi.fn(),
  update: vi.fn(),
  invalidate: vi.fn(),
  allowed: { value: true },
}))
vi.mock('@/lib/data/api/assistant', async (original) => ({
  ...(await original()),
  saveDescriptions: fakes.save,
}))
vi.mock('@/lib/data/api/tables', async (original) => ({
  ...(await original()),
  getTables: () => Promise.resolve({ items: [], domains: [] }),
}))
vi.mock('@/lib/data/api/incidents', async (original) => ({
  ...(await original()),
  updateIncident: fakes.update,
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: fakes.allowed.value, reason: null }),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  getRouteApi: () => ({ useLoaderData: () => ({ me: {} }) }),
  useRouter: () => ({ invalidate: fakes.invalidate }),
}))

beforeEach(() => {
  vi.resetAllMocks()
  fakes.allowed.value = true
  fakes.save.mockResolvedValue({ change: 'c-1', state: 'live' })
})
afterEach(cleanup)

const limit = (table: Partial<ListedTable> = {}, more?: Partial<TableAbout>) =>
  render(
    <LateAfterOf env="prod" about={about({ table: listed(table), ...more })} />,
  )
const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole('button', { name }))
const sent = () => fakes.save.mock.lastCall?.[0].data
const hours = 3600
const closed = () =>
  waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())

it('says when a table is late, in hours or days', async () => {
  limit({}, { next_at: null })
  await press('Say when it’s late')
  expect(await axe(document.body)).toHaveProperty('violations', [])
  expect(screen.getByRole('button', { name: 'Save' })).toHaveProperty(
    'disabled',
    true,
  )
  await userEvent.type(screen.getByRole('spinbutton'), '26{Enter}')
  await closed()
  expect(sent()).toEqual({
    env: 'prod',
    asset_id: 'dlt_sales_orders',
    freshness_hours: 26,
  })
  expect(fakes.invalidate).toHaveBeenCalledOnce()
})

it('changes a limit set here, and takes it off', async () => {
  limit({ late_after_seconds: 72 * hours, late_after_from: 'descriptions' })
  await press('Change when dlt_sales_orders is late')
  const field = screen.getByRole('spinbutton')
  expect(field).toHaveProperty('value', '3')
  expect(screen.getByRole('button', { name: 'Save' })).toHaveProperty(
    'disabled',
    true,
  )
  await userEvent.clear(field)
  await userEvent.type(field, '7')
  await press('Save')
  await closed()
  expect(sent()).toMatchObject({ freshness_hours: 7 * 24 })
  await press('Change when dlt_sales_orders is late')
  await press('Take the limit off')
  await closed()
  expect(sent()).toMatchObject({ freshness_hours: 0 })
})

it('says where another limit comes from, which stays there', async () => {
  limit({ late_after_seconds: 30 * hours, late_after_from: 'code' })
  await press('Change when dlt_sales_orders is late')
  expect(
    screen.getByText(/late after 30 hours now, as its code says/),
  ).toBeTruthy()
  expect(screen.queryByRole('button', { name: /off/ })).toBeNull()
  // The same number is worth saving: from then on it is kept here.
  await press('Save')
  await closed()
  expect(sent()).toMatchObject({ freshness_hours: 30 })
})

it('refuses a part of an hour', async () => {
  limit({}, { next_at: null })
  await press('Say when it’s late')
  await userEvent.type(screen.getByRole('spinbutton'), '1.5{Enter}')
  expect(fakes.save).not.toHaveBeenCalled()
})

it('says what a table or a column is', async () => {
  const { rerender } = render(
    <WhatItIs env="prod" table="dlt_orders" text={null} />,
  )
  await press('Say what dlt_orders is')
  await userEvent.type(screen.getByLabelText('Description'), ' One order. ')
  await press('Save')
  await closed()
  expect(sent()).toEqual({
    env: 'prod',
    asset_id: 'dlt_orders',
    description: 'One order.',
  })
  rerender(<WhatItIs env="prod" table="dlt_orders" column="id" text="" />)
  await press('Say what id is')
  await userEvent.type(screen.getByLabelText('Description'), 'Its number.')
  await press('Save')
  await closed()
  expect(sent()).toEqual({
    env: 'prod',
    asset_id: 'dlt_orders',
    columns: { id: 'Its number.' },
  })
  rerender(<WhatItIs env="prod" table="dlt_orders" text="One order." />)
  expect(screen.queryByRole('button')).toBeNull()
})

it('writes what happened, and keeps the words when that fails', async () => {
  const incident = {
    id: 'i-1',
    title: 'Orders are late',
    version: 3,
    description: '',
  } as IncidentRecord
  render(<WhatHappened env="prod" incident={incident} />)
  await press('Write it')
  const field = screen.getByLabelText('What happened')
  await userEvent.type(field, 'The shop was down.')
  fakes.update.mockRejectedValueOnce(new Error('Someone changed it.'))
  await press('Save')
  expect(await screen.findByText('Someone changed it.')).toBeTruthy()
  expect(field).toHaveProperty('value', 'The shop was down.')
  await press('Save')
  await closed()
  expect(fakes.update.mock.lastCall?.[0].data).toMatchObject({
    id: 'i-1',
    version: 3,
    update: { description: 'The shop was down.' },
  })
})

it('offers nothing to someone who may not change it', () => {
  fakes.allowed.value = false
  limit({}, { next_at: null })
  render(<WhatItIs env="prod" table="dlt_orders" text={null} />)
  expect(screen.getByText(/Nobody has said what this is yet/)).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
})

it('names who looks after an incident', async () => {
  const incident = {
    id: 'i-1',
    title: 'Orders are late',
    version: 3,
    owner: 'Sales',
  } as IncidentRecord
  render(<IncidentOwner env="prod" incident={incident} />)
  await press('Change the owner of Orders are late')
  await press('Take the owner off')
  await closed()
  expect(fakes.update.mock.lastCall?.[0].data).toMatchObject({
    id: 'i-1',
    version: 3,
    update: { owner: null },
  })
})
