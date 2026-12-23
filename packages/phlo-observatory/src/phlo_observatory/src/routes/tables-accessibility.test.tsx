// @vitest-environment jsdom
/** Checks the list of tables: finding one among hundreds, and what is shown when none fits. */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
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
    expect(
      screen.getByText(/26 of them are behind\. 200 have never loaded/),
    ).toBeTruthy()
    const row = screen
      .getByRole('link', { name: 'dlt_finance_orders' })
      .closest('tr')
    expect(row?.textContent).toContain('failed since')
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('searches from the first page again', async () => {
    show(page(), { page: 4, team: 'finance' })
    fireEvent.change(
      screen.getByPlaceholderText('Search names, columns and descriptions'),
      { target: { value: 'orders' } },
    )
    await waitFor(() => expect(state.navigate).toHaveBeenCalled())
    expect(wentTo()).toMatchObject({
      q: 'orders',
      team: 'finance',
      page: undefined,
    })
  })

  it('puts a filter on and takes it off again', async () => {
    const user = userEvent.setup()
    show(page())
    const group = () =>
      screen.getByRole('group', { name: 'How they are doing' })
    await user.click(within(group()).getAllByRole('button')[0])
    const { state: chosen } = wentTo()
    expect(chosen).toBeTruthy()
    cleanup()
    show(page(), { state: chosen })
    const pressed = within(group()).getByRole('button', { pressed: true })
    await user.click(pressed)
    expect(wentTo().state).toBeUndefined()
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
    expect(screen.getByRole('link', { name: 'dlt_sales_orders' })).toBeTruthy()
  })
})
