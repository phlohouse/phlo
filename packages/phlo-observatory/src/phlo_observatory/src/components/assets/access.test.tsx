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
      { name: 'trino', description: 'Own user', applies_to: 'listed_users' },
      { name: 'trino-preview', description: 'Service', applies_to: 'everyone' },
    ],
  },
  {
    engine: 'duckdb',
    selected: false,
    surfaces: [
      { name: 'duckdb-pipelines', description: 'Raw', applies_to: 'nobody' },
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
    expect(restrictedLabel(policy)).toBe('Masked and filtered')
    expect(restrictedLabel({ ...policy, row_filter: null })).toBe('Masked')
    expect(restrictedLabel({ ...policy, column_masks: [] })).toBe('Filtered')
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
      'Everyone except dagster is restricted.',
    )
  })
})

describe('AccessTab', () => {
  it('shows masks, the filter, surfaces and uncovered engines', async () => {
    const { container } = render(
      <AccessTab asset={asset} data={protectedView} />,
    )
    const table = screen.getByRole('table', { name: 'Column access' })
    const email = within(table).getByText('email').closest('[role="row"]')
    expect(email?.textContent).toContain("Masked'***'")
    expect(within(table).getByText('Not in the observed schema')).toBeTruthy()
    expect(screen.getByText("region = 'EU'")).toBeTruthy()
    expect(screen.getByText('Selected engine')).toBeTruthy()
    expect(screen.getByText(/clickhouse does not apply/)).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('tells a user what they see on each surface', async () => {
    render(<AccessTab asset={asset} data={protectedView} />)
    await userEvent.type(screen.getByLabelText('User name to check'), 'admin')
    const result = screen.getByRole('table', { name: 'What admin sees' })
    const rows = within(result).getAllByRole('row')
    expect(rows.map((row) => row.textContent)).toEqual([
      'trinoRaw data',
      'trino-previewMasked and filtered',
      'duckdb-pipelinesRaw data',
    ])
  })

  it('reports an unenforceable configuration without a column table', () => {
    render(
      <AccessTab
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
    expect(screen.getByText('Table allow-lists')).toBeTruthy()
    expect(screen.getByText('consumer_a')).toBeTruthy()
    expect(screen.getByText(/who cannot read it/)).toBeTruthy()
  })

  it('tells an allow-listed user they cannot read the table', async () => {
    render(
      <AccessTab
        asset={asset}
        data={{
          ...protectedView,
          allow_listed_readers: [],
          allow_listed_denied: ['consumer_a'],
        }}
      />,
    )
    await userEvent.type(
      screen.getByLabelText('User name to check'),
      'consumer_a',
    )
    const result = screen.getByRole('table', { name: 'What consumer_a sees' })
    expect(within(result).getAllByRole('row')[0].textContent).toBe(
      'trinoNo access',
    )
  })
})
