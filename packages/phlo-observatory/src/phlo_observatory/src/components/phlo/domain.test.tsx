// @vitest-environment jsdom
/** Checks the headings that say which domain the tables in a list belong to. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { useDomains } from '@/components/phlo/domain'
import { DataTable } from '@/components/ui/table'

afterEach(cleanup)

type Row = { name: string; domain: string; late?: boolean }
const rows: Array<Row> = [
  { name: 'orders', domain: 'Shop' },
  { name: 'loose', domain: 'No domain' },
  { name: 'entries', domain: 'Diabetes', late: true },
  { name: 'items', domain: 'Shop' },
]

function List({ all = rows, first }: { all?: Array<Row>; first?: number }) {
  const { groups } = useDomains(all, ({ domain }) => domain, {
    isBehind: ({ late }) => late === true,
    first,
  })
  return (
    <DataTable
      label="Tables"
      groups={groups}
      rowKey={({ name }) => name}
      columns={[{ key: 'name', head: 'Name', cell: ({ name }) => name }]}
    />
  )
}
const headings = () =>
  screen.queryAllByRole('rowheader').map((each) => each.textContent)
const names = () => screen.getAllByRole('cell').map((each) => each.textContent)

it('has a heading for each domain, and folds one', async () => {
  render(<List />)
  expect(headings()).toEqual([
    'Diabetes1 table1 behind',
    'Shop2 tables',
    'No domain1 table',
  ])
  expect(names()).toEqual(['entries', 'orders', 'items', 'loose'])
  expect(await axe(document.body)).toHaveProperty('violations', [])
  const shop = screen.getByRole('button', { name: /Shop/ })
  await userEvent.click(shop)
  expect(shop.getAttribute('aria-expanded')).toBe('false')
  expect(names()).toEqual(['entries', 'loose'])
})

it('needs no heading for one domain', () => {
  render(<List all={rows.filter(({ domain }) => domain === 'Shop')} />)
  expect(headings()).toEqual([])
  expect(names()).toEqual(['orders', 'items'])
})

it('counts all of a domain while it shows a few', () => {
  render(<List first={2} />)
  expect(headings()).toEqual(['Diabetes1 table1 behind', 'Shop2 tables'])
  expect(names()).toEqual(['entries', 'orders'])
})

it('opens one domain only when there are many tables', () => {
  render(
    <List
      all={Array.from({ length: 120 }, (_, at) => ({
        name: `t${at}`,
        domain: at < 20 ? 'Diabetes' : 'Shop',
      }))}
    />,
  )
  expect(names()).toHaveLength(20)
  expect(headings()).toEqual(['Diabetes20 tables', 'Shop100 tables'])
})
