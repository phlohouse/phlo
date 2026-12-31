// @vitest-environment jsdom
/** What the code promises about a table is shown as people say it, with what is missing. */
import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { DeclaredView, productState, tableOf } from './declared'
import type { ReactNode } from 'react'
import type { DeclaredProduct } from '@/lib/data/api/data-products'
import type { ListedTable } from '@/lib/data/api/tables'

vi.mock('@tanstack/react-router', () => ({
  Link: ({ children, to }: { children: ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
}))
vi.mock('./publish', () => ({ PublishButton: () => <button>Publish</button> }))
vi.mock('@/components/assets/table-owner', () => ({
  TableOwner: ({ owner }: { owner: string | null }) => <span>{owner}</span>,
}))

const product = {
  table_id: 'gold.daily_sales',
  asset_id: null,
  owner: null,
  classifications: [],
  publication_state: null,
  review_state: null,
  approval_state: null,
  readiness: { action: 'publish', ready: false, reasons: ['Nobody owns it.'] },
} as unknown as DeclaredProduct

describe('a data product that the code declares', () => {
  it('says how far it has come', () => {
    expect(productState(product)).toBe('Not published')
    expect(productState({ ...product, review_state: 'claimed' })).toBe(
      'Claimed',
    )
    expect(
      productState({
        ...product,
        review_state: 'claimed',
        publication_state: 'published',
      }),
    ).toBe('Published')
  })

  it('finds its table by the name of its asset, and by its place', () => {
    const orders = { asset_id: 'dlt_orders', relation: 'raw.orders' }
    const sales = { asset_id: 'daily_sales', relation: 'gold.daily_sales' }
    const tables = [orders, sales] as Array<ListedTable>
    expect(tableOf({ ...product, table_id: 'dlt_orders' }, tables)).toBe(orders)
    expect(tableOf(product, tables)).toBe(sales)
    expect(tableOf({ ...product, table_id: 'raw.gone' }, tables)).toBe(
      undefined,
    )
  })

  it('says what is missing, and offers a table only when there is one', () => {
    const view = render(
      <DeclaredView env="dev" product={product} onChanged={vi.fn()} />,
    )
    expect(screen.getByText('Not ready to publish')).toBeTruthy()
    expect(screen.getByText('Nobody owns it.')).toBeTruthy()
    expect(screen.getByText('Nobody yet')).toBeTruthy()
    expect(screen.queryByText('Open the table')).toBeNull()
    expect(screen.getByText('Publish')).toBeTruthy()

    const table = {
      asset_id: 'daily_sales',
      description: 'What each day brought in.',
    } as ListedTable
    view.rerender(
      <DeclaredView
        env="dev"
        product={product}
        table={table}
        onChanged={vi.fn()}
      />,
    )
    expect(screen.getByText('Open the table')).toBeTruthy()
    expect(screen.getByText('What each day brought in.')).toBeTruthy()

    const published = { ...product, publication_state: 'published' }
    view.rerender(
      <DeclaredView env="dev" product={published} onChanged={vi.fn()} />,
    )
    expect(screen.queryByText('Publish')).toBeNull()
  })
})
