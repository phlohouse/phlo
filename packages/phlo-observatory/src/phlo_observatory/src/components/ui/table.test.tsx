// @vitest-environment jsdom
/** Checks what a table shows when there is nothing in it, or nothing open. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { DataTable } from './table'

const columns = [{ key: 'name', head: 'Name', cell: (row: string) => row }]
afterEach(cleanup)

it('keeps the titles of groups that are all closed', () => {
  render(
    <DataTable
      label="Jobs"
      columns={columns}
      groups={[
        { key: 'a', title: <button>finance</button>, rows: [] },
        { key: 'b', title: <button>sales</button>, rows: [] },
      ]}
      empty="No jobs."
    />,
  )
  expect(screen.getAllByRole('button')).toHaveLength(2)
  expect(screen.queryByText('No jobs.')).toBeNull()
})

it('says so when there is nothing', () => {
  render(
    <DataTable label="Jobs" columns={columns} rows={[]} empty="No jobs." />,
  )
  expect(screen.getByText('No jobs.')).toBeTruthy()
})
