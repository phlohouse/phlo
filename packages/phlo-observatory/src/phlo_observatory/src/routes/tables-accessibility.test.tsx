// @vitest-environment jsdom
/** Checks the list of tables: finding one among hundreds, and what is shown when none fits. */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { page } from '@/lib/table.fixture'
import { Route } from './_app/assets/index'
import type * as React from 'react'
import type { TableList, TablePage } from '@/lib/data/api/tables'

type Search = Record<string, unknown>
const state = vi.hoisted(
  (): {
    navigate: ReturnType<typeof vi.fn>
    data: Record<string, unknown>
    search: Record<string, unknown>
  } => ({ navigate: vi.fn(), data: {}, search: {} }),
)

vi.mock('@/lib/data/api/assets', async (original) => ({
  ...(await original()),
  getAssetDetail: () => new Promise(() => undefined),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  createFileRoute: () => (options: object) => ({
    options,
    useLoaderData: () => state.data,
    useSearch: () => state.search,
    useNavigate: () => state.navigate,
  }),
  useNavigate: () => state.navigate,
  useRouter: () => ({ invalidate: vi.fn() }),
  useRouterState: () => 1,
  Link: ({
    to,
    children,
    params,
    ...rest
  }: {
    to: string
    children: React.ReactNode
    params?: Record<string, string>
    'aria-current'?: 'page'
  }) => (
    <a
      href={params ? `${to}#${Object.values(params).join()}` : to}
      aria-current={rest['aria-current']}
    >
      {children}
    </a>
  ),
}))

// jsdom lays nothing out, so there is nothing to scroll.
Element.prototype.scrollIntoView = vi.fn()
beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

function show(
  tables: TablePage,
  search: Search = {},
  lists: Array<TableList> | null = [],
) {
  state.data = { tables, lists }
  state.search = { env: 'prod', ...search }
  const Page = Route.options.component
  if (!Page) throw new Error('The page is missing')
  return render(
    <main>
      <Page />
    </main>,
  )
}

/** The address the page last went to. */
function wentTo(): Search {
  const { search } = state.navigate.mock.lastCall?.[0] as {
    search: (previous: Search) => Search
  }
  return search(state.search)
}

describe('Tables', () => {
  it('leads with what needs someone and has no accessibility problems', async () => {
    const { container } = show(page())
    expect(screen.getByText('Behind 26')).toBeTruthy()
    expect(screen.getByText('Never loaded 200')).toBeTruthy()
    // The first one shows beside the list.
    const first = screen.getByRole('button', { name: 'dlt_finance_orders' })
    expect(first.getAttribute('aria-current')).toBe('true')
    const row = first.closest('tr')
    expect(row?.textContent).toContain(', failed')
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('searches from the first page again', async () => {
    show(page(), { page: 4, domain: 'Finance' })
    fireEvent.change(
      screen.getByPlaceholderText('Search names, columns and descriptions'),
      { target: { value: 'orders' } },
    )
    await waitFor(() => expect(state.navigate).toHaveBeenCalled())
    expect(wentTo()).toMatchObject({
      q: 'orders',
      domain: 'Finance',
      page: undefined,
    })
  })

  it('puts a filter on and takes it off again', async () => {
    const user = userEvent.setup()
    show(page(), { page: 3, pick: 'dlt_sales_orders' })
    await user.click(screen.getByRole('button', { name: 'Behind 26' }))
    expect(wentTo()).toMatchObject({
      state: 'attention',
      page: undefined,
      pick: undefined,
    })
    cleanup()
    show(page(), { state: 'attention' })
    await user.click(screen.getByRole('button', { name: 'All 402' }))
    expect(wentTo().state).toBeUndefined()
  })

  it('opens a table beside the list', async () => {
    show(page())
    await userEvent.click(
      screen.getByRole('button', { name: 'dlt_sales_orders' }),
    )
    expect(wentTo().pick).toBe('dlt_sales_orders')
  })

  it('suggests a name when nothing was found', async () => {
    const { container } = show(
      page({ items: [], matched: 0, did_you_mean: 'dlt_sales_orders' }),
      { q: 'dlt_sale_ordres' },
    )
    expect(screen.getByText('dlt_sales_orders')).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('says when the columns have not been searched yet', () => {
    show(page({ columns_searched: false }), { q: 'email' })
    expect(screen.getByText(/still reading the column names/)).toBeTruthy()
  })

  it('works without the lists when they cannot be read', () => {
    show(page(), {}, null)
    expect(
      screen.getByRole('button', { name: 'dlt_sales_orders' }),
    ).toBeTruthy()
  })
})
