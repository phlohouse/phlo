// @vitest-environment jsdom
/** Checks the panel about one row of an answer. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { about } from '@/lib/table.fixture'
import { ResultsGrid } from './result-views'
import { RowPane } from './row-pane'
import type * as React from 'react'
import type { QueryResult } from '@/lib/data/api/query'

vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouterState: () => 1,
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
}))
vi.mock('@/lib/data/api/tables', async (original) => ({
  ...(await original()),
  getTableAbout: () => Promise.resolve(about()),
}))
vi.mock('@/lib/data/api/assets', async (original) => ({
  ...(await original()),
  getAssetChecks: () => Promise.reject(new Error('Not now.')),
}))
afterEach(cleanup)

const result: QueryResult = {
  columns: [
    { name: 'id', type: 'varchar' },
    { name: 'customer', type: 'varchar' },
    { name: 'total', type: 'double' },
  ],
  rows: [
    { id: 'a', customer: 'x', total: 5 },
    { id: 'b', customer: 'x', total: 10 },
    { id: 'c', customer: 'y', total: null },
  ],
  has_more: false,
}
const show = (at: number, onPick = vi.fn()) => {
  const shown = render(
    <RowPane
      env="prod"
      result={result}
      sql="select * from raw.orders"
      tables={[
        {
          sql: 'raw.orders',
          schema: 'raw',
          name: 'orders',
          asset: 'dlt_orders',
          domain: 'Sales',
          description: null,
          uses: 1,
        },
      ]}
      at={at}
      onPick={onPick}
    />,
  )
  return { ...shown, onPick }
}

describe('one row of an answer', () => {
  it('shows its values, what it shares, where it sits and its table', async () => {
    const { container, onPick } = show(0)
    expect(screen.getByText('Row 1 of 3, from raw.orders')).toBeTruthy()
    expect(screen.getByText('About this table')).toBeTruthy()
    expect(await screen.findAllByText('Sales')).toHaveLength(2)
    expect(screen.getByRole('img', { name: /How total spreads/ })).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
    const user = userEvent.setup()
    const same = screen.getByRole('table', {
      name: 'Rows with the same customer',
    })
    await user.click(within(same).getByRole('button', { name: 'b' }))
    expect(onPick).toHaveBeenLastCalledWith(1)
    await user.click(screen.getByRole('button', { name: 'Close' }))
    expect(onPick).toHaveBeenLastCalledWith(null)
  })

  it('counts what each column holds', async () => {
    show(2)
    expect(screen.getByText('empty')).toBeTruthy()
    await userEvent.click(screen.getByRole('tab', { name: 'Columns' }))
    const row = screen
      .getByText('total', { selector: 'td *, td' })
      .closest('tr')
    expect(row?.textContent).toMatch(/21$/)
  })
})

describe('the answer', () => {
  it('lets someone pick a row only where a panel shows it', async () => {
    const onPick = vi.fn()
    const { rerender } = render(
      <ResultsGrid result={result} picked={0} onPick={onPick} />,
    )
    const first = screen.getByRole('button', { name: 'Look at row 1' })
    expect(first.getAttribute('aria-current')).toBe('true')
    await userEvent.click(screen.getByRole('button', { name: 'Look at row 3' }))
    expect(onPick).toHaveBeenCalledWith(2)
    rerender(<ResultsGrid result={result} />)
    expect(screen.queryByRole('button')).toBeNull()
  })
})
