// @vitest-environment jsdom
/** Verifies the Access tab shows masked columns, the row filter and what a named user sees on each engine surface. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import {
  columnAccess,
  isRestricted,
  restrictedLabel,
  restrictedReaders,
} from '@/lib/table-access'
import { AccessTab } from './access'
import type { ApiAssetDetail, TableAccess } from '@/lib/data/api/assets'

afterEach(cleanup)

const asset = {
  columns: [
    { name: 'id', type: 'bigint', description: null },
    { name: 'email', type: 'varchar', description: null },
  ],
} as unknown as ApiAssetDetail

const surfaces: TableAccess['enforcers'] = [
  {
    engine: 'trino',
    selected: true,
    surfaces: [
      {
        name: 'trino',
        description: 'Own user',
        applies_to: 'listed_users',
        in_observatory: false,
      },
      {
        name: 'trino-preview',
        description: 'Service',
        applies_to: 'everyone',
        in_observatory: true,
      },
    ],
  },
  {
    engine: 'duckdb',
    selected: false,
    surfaces: [
      {
        name: 'duckdb-pipelines',
        description: 'Raw',
        applies_to: 'nobody',
        in_observatory: false,
      },
    ],
  },
]

const policy: NonNullable<TableAccess['policy']> = {
  table: 'sales.customers',
  catalog: null,
  users: ['analyst'],
  except_users: null,
  column_masks: [
    { column: 'EMAIL', mask: "'***'" },
    { column: 'ssn', mask: 'NULL' },
  ],
  row_filter: "region = 'EU'",
}

const protectedView: TableAccess = {
  env: 'dev',
  table_name: 'sales.customers',
  status: 'protected',
  message: null,
  policy,
  enforcers: surfaces,
  unenforced_engines: ['clickhouse'],
  allow_listed_readers: [],
  allow_listed_denied: [],
}

describe('table access helpers', () => {
  it('matches masks to observed columns and keeps unmatched masks', () => {
    expect(columnAccess(asset.columns, policy)).toEqual([
      { name: 'id', type: 'bigint', mask: null, observed: true },
      { name: 'email', type: 'varchar', mask: "'***'", observed: true },
      { name: 'ssn', type: null, mask: 'NULL', observed: false },
    ])
  })

  it('names what a restricted reader gets', () => {
    expect(restrictedLabel(policy)).toBe('Some columns and rows hidden')
    expect(restrictedLabel({ ...policy, row_filter: null })).toBe(
      'Some columns hidden',
    )
    expect(restrictedLabel({ ...policy, column_masks: [] })).toBe(
      'Some rows hidden',
    )
  })

  it('applies users, except_users and surface scope', () => {
    expect(isRestricted(policy, 'analyst', 'listed_users')).toBe(true)
    expect(isRestricted(policy, 'admin', 'listed_users')).toBe(false)
    expect(isRestricted(policy, 'admin', 'everyone')).toBe(true)
    expect(isRestricted(policy, 'analyst', 'nobody')).toBe(false)
    const except = { ...policy, users: null, except_users: ['dagster'] }
    expect(isRestricted(except, 'dagster', 'listed_users')).toBe(false)
    expect(isRestricted(except, 'someone', 'listed_users')).toBe(true)
    expect(restrictedReaders(except)).toBe(
      'Some of it is hidden from everyone except dagster.',
    )
  })
})

describe('AccessTab', () => {
  it('shows masks, the filter, surfaces and uncovered engines', async () => {
    const { container } = render(
      <AccessTab
        opened={null}
        queries={null}
        asset={asset}
        data={protectedView}
      />,
    )
    const table = screen.getByRole('table', { name: 'Column access' })
    const email = within(table).getByText('email').closest('tr')
    expect(email?.textContent).toContain("Hidden'***'")
    expect(within(table).getByText('Not a column of this table')).toBeTruthy()
    expect(screen.getByText("region = 'EU'")).toBeTruthy()
    expect(screen.getByText('Used here')).toBeTruthy()
    expect(screen.getByText(/clickhouse does not hide/)).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('tells a user what they see on each surface', async () => {
    render(
      <AccessTab
        opened={null}
        queries={null}
        asset={asset}
        data={protectedView}
      />,
    )
    await userEvent.type(screen.getByLabelText('Their user name'), 'admin')
    const result = screen.getByRole('table', { name: 'What admin sees' })
    const rows = within(result).getAllByRole('row')
    expect(rows.map((row) => row.textContent)).toEqual([
      'Reading throughSees',
      'trinoEverything',
      'trino-previewSome columns and rows hidden',
      'duckdb-pipelinesEverything',
    ])
  })

  it('reports an unenforceable configuration without a column table', () => {
    render(
      <AccessTab
        opened={null}
        queries={null}
        asset={asset}
        data={{
          ...protectedView,
          status: 'unenforced',
          policy: null,
          message: 'no installed component declares it',
        }}
      />,
    )
    expect(screen.getByRole('alert').textContent).toContain(
      'no installed component',
    )
    expect(screen.queryByRole('table', { name: 'Column access' })).toBeNull()
  })

  it('shows table allow-lists and who they keep out', () => {
    render(
      <AccessTab
        opened={null}
        queries={null}
        asset={asset}
        data={{
          ...protectedView,
          status: 'open',
          policy: null,
          allow_listed_readers: ['bi_tool'],
          allow_listed_denied: ['consumer_a'],
        }}
      />,
    )
    expect(screen.getByText('Who can read it at all')).toBeTruthy()
    expect(screen.getByText('consumer_a')).toBeTruthy()
    expect(screen.getByText(/cannot read it at all/)).toBeTruthy()
  })

  it('tells an allow-listed user they cannot read the table', async () => {
    render(
      <AccessTab
        opened={null}
        queries={null}
        asset={asset}
        data={{
          ...protectedView,
          allow_listed_readers: [],
          allow_listed_denied: ['consumer_a'],
        }}
      />,
    )
    await userEvent.type(screen.getByLabelText('Their user name'), 'consumer_a')
    const result = screen.getByRole('table', { name: 'What consumer_a sees' })
    expect(within(result).getAllByRole('row')[1].textContent).toBe(
      'trinoNo access',
    )
  })
})
