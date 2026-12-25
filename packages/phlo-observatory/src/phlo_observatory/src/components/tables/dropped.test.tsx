// @vitest-environment jsdom
/** Checks the list of dropped tables, and bringing one back from it. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { DroppedTables } from './dropped'
import type { DroppedTable } from '@/lib/data/api/dropped-tables'

const { invalidate, list, restore } = vi.hoisted(() => ({
  invalidate: vi.fn(),
  list: vi.fn(),
  restore: vi.fn(),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({ invalidate }),
}))
vi.mock('@/lib/data/api/dropped-tables', () => ({
  getDroppedTables: list,
  restoreDroppedTable: restore,
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const dropped = (table: string, more?: Partial<DroppedTable>) => ({
  table,
  drop_id: `drop of ${table}`,
  dropped_at: '2026-12-24T09:00:00Z',
  dropped_by: null,
  kept_until: null,
  name_taken: false,
  may_restore: true,
  ...more,
})
const found = (items: Array<DroppedTable>, unavailable: string | null = null) =>
  list.mockImplementation(({ data }) =>
    Promise.resolve({ env: 'prod', days: data.days, unavailable, items }),
  )
const show = () => render(<DroppedTables env="prod" onClose={vi.fn()} />)

describe('the dropped tables', () => {
  it('brings one back, and says so in its line', async () => {
    found([
      dropped('raw.orders', { dropped_by: 'ada@example.com' }),
      dropped('raw.items', { may_restore: false }),
    ])
    restore.mockResolvedValue({ env: 'prod', table: 'raw.orders' })
    const { baseElement } = show()
    const [orders, items] = await screen.findAllByRole('listitem')
    expect(orders.textContent).toContain('by ada@example.com')
    expect(within(items).queryByRole('button')).toBeNull()
    expect((await axe(baseElement)).violations).toEqual([])
    await userEvent.click(within(orders).getByRole('button'))
    expect(restore.mock.calls[0]?.[0].data).toMatchObject({
      table: 'raw.orders',
      drop_id: 'drop of raw.orders',
      as_name: undefined,
    })
    expect(await within(orders).findByText(/is back/)).toBeTruthy()
    expect(within(orders).queryByRole('button')).toBeNull()
    expect(invalidate).toHaveBeenCalled()
  })

  it('asks for another name when there is a table of that name', async () => {
    found([dropped('raw.orders', { name_taken: true })])
    restore.mockRejectedValue(new Error('raw.old is taken too.'))
    show()
    const name = await screen.findByRole('textbox')
    expect((name as HTMLInputElement).value).toBe('raw.orders_before')
    await userEvent.clear(name)
    await userEvent.type(name, 'raw.old{Enter}')
    expect(restore.mock.calls[0]?.[0].data.as_name).toBe('raw.old')
    expect(await screen.findByText('raw.old is taken too.')).toBeTruthy()
  })

  it('looks further back when asked', async () => {
    found([])
    show()
    expect(await screen.findByText(/last 30 days/)).toBeTruthy()
    await userEvent.click(
      screen.getByRole('button', { name: 'Look further back' }),
    )
    expect(await screen.findByText(/none that can still/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /further/ })).toBeNull()
  })

  it('says why there are none, or that they could not be read', async () => {
    found([], 'The table store shelf cannot bring back a table.')
    const { unmount } = show()
    expect(await screen.findByText(/shelf cannot/)).toBeTruthy()
    unmount()
    list.mockRejectedValue(new Error('No answer.'))
    show()
    expect(await screen.findByText('No answer.')).toBeTruthy()
  })
})
