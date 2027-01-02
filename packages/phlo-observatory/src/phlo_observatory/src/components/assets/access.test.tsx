// @vitest-environment jsdom
/** Verifies the Access tab shows masked columns, the row filter and what a named user sees on each engine surface. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import {
  columnAccess,
  isRestricted,
  restrictedLabel,
  restrictedReaders,
  whom,
} from '@/lib/table-access'
import { AccessTab } from './access'
import type { ReactNode } from 'react'
import type { Policy } from '@/lib/table-access'
import type { ApiAssetDetail, TableAccess } from '@/lib/data/api/assets'

vi.mock('@tanstack/react-router', () => ({
  Link: ({ children }: { children: ReactNode }) => (
    <a href="/query">{children}</a>
  ),
}))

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
        roles_hold: true,
      },
      {
        name: 'trino-preview',
        description: 'Service',
        applies_to: 'readers',
        in_observatory: true,
        roles_hold: true,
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
        roles_hold: true,
      },
    ],
  },
]

const policy: Policy = {
  table: 'sales.customers',
  catalog: null,
  users: ['analyst'],
  except_users: null,
  roles: null,
  except_roles: null,
  column_masks: [
    { column: 'EMAIL', mask: null, label: 'personal', earlier: false },
    { column: 'ssn', mask: 'NULL', label: null, earlier: false },
    { column: 'gone', mask: null, label: 'personal', earlier: true },
  ],
  row_filter: "region = 'EU'",
}

const protectedView: TableAccess = {
  env: 'dev',
  table_name: 'sales.customers',
  status: 'protected',
  message: null,
  policies: [policy],
  hidden_from_you: null,
  enforcers: surfaces,
  unenforced_engines: ['clickhouse'],
  allow_listed_readers: [],
  allow_listed_denied: [],
  labels: [
    { column: 'email', label: 'personal', made_from: 'raw.customers.contact' },
  ],
  not_followed: null,
}

const through = (
  applies_to: 'readers' | 'listed_users' | 'everyone' | 'nobody',
  roles_hold = true,
) => ({ applies_to, roles_hold })

describe('table access helpers', () => {
  it('matches masks to observed columns and keeps unmatched masks', () => {
    const to = 'analyst'
    expect(columnAccess(asset.columns, [policy])).toEqual([
      { name: 'id', type: 'bigint', masks: [], labels: [], observed: true },
      {
        name: 'email',
        type: 'varchar',
        masks: [{ mask: null, label: 'personal', earlier: false, to }],
        labels: [],
        observed: true,
      },
      {
        name: 'ssn',
        type: null,
        masks: [{ mask: 'NULL', label: null, earlier: false, to }],
        labels: [],
        observed: false,
      },
    ])
  })

  it('names what a restricted reader gets', () => {
    expect(restrictedLabel([policy])).toBe('Some columns and rows hidden')
    expect(restrictedLabel([{ ...policy, row_filter: null }])).toBe(
      'Some columns hidden',
    )
    expect(restrictedLabel([{ ...policy, column_masks: [] }])).toBe(
      'Some rows hidden',
    )
  })

  it('applies users, except_users and surface scope', () => {
    expect(isRestricted(policy, 'analyst', through('listed_users'))).toBe(true)
    expect(isRestricted(policy, 'admin', through('listed_users'))).toBe(false)
    expect(isRestricted(policy, 'admin', through('everyone'))).toBe(true)
    expect(isRestricted(policy, 'analyst', through('nobody'))).toBe(false)
    const except = { ...policy, users: null, except_users: ['dagster'] }
    expect(isRestricted(except, 'dagster', through('listed_users'))).toBe(false)
    expect(isRestricted(except, 'someone', through('listed_users'))).toBe(true)
    expect(restrictedReaders([policy, except])).toBe(
      'Some of it is hidden from analyst, and from everyone except dagster.',
    )
  })

  it('applies a rule for roles, and takes an engine without roles to hide more', () => {
    const sales = { ...policy, users: ['bi'], roles: ['sales'] }
    expect(whom(sales)).toBe('role sales and bi')
    expect(isRestricted(sales, 'sales', through('readers'))).toBe(true)
    expect(isRestricted(sales, 'ana', through('readers'))).toBe(false)
    expect(isRestricted(sales, 'ana', through('listed_users'))).toBe(true)
    expect(isRestricted(sales, 'ana', through('listed_users', false))).toBe(
      false,
    )
    const but = {
      ...policy,
      users: null,
      except_users: ['etl'],
      except_roles: ['finance'],
    }
    expect(isRestricted(but, 'finance', through('readers'))).toBe(false)
    expect(isRestricted(but, 'sales', through('readers'))).toBe(true)
    expect(isRestricted(but, 'finance', through('listed_users'))).toBe(true)
    expect(isRestricted(but, 'etl', through('listed_users'))).toBe(false)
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
    expect(email?.textContent).toContain('analyst, shown as nothing')
    expect(email?.textContent).toContain(
      'personal, made from raw.customers.contact',
    )
    expect(within(table).getByText('Not a column of this table')).toBeTruthy()
    expect(screen.getByText("region = 'EU'")).toBeTruthy()
    expect(screen.getByText(/a copy of this data in clickhouse/)).toBeTruthy()
    expect(screen.queryByText('Own user')).toBeNull()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('names where a rule about roles hides nothing', () => {
    const [trino, duckdb] = surfaces
    render(
      <AccessTab
        opened={null}
        queries={null}
        asset={asset}
        data={{
          ...protectedView,
          policies: [{ ...policy, users: null, except_roles: ['admin'] }],
          enforcers: [
            {
              ...trino,
              surfaces: trino.surfaces.map((surface) => ({
                ...surface,
                roles_hold: surface.in_observatory,
              })),
            },
            duckdb,
          ],
        }}
      />,
    )
    expect(screen.getByText('Own user')).toBeTruthy()
    expect(screen.queryByText('Service')).toBeNull()
  })

  it('shows labels that hide nothing yet, and what phlo cannot follow', () => {
    render(
      <AccessTab
        opened={null}
        queries={null}
        asset={asset}
        data={{
          ...protectedView,
          status: 'not_configured',
          policies: [],
          not_followed: 'phlo cannot follow columns into sales.customers.',
        }}
      />,
    )
    const table = screen.getByRole('table', { name: 'Column access' })
    expect(
      within(table).getByText('email').closest('tr')?.textContent,
    ).toContain('personal, made from raw.customers.contactNobody')
    expect(screen.getByText(/cannot follow columns/)).toBeTruthy()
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
    await userEvent.type(
      screen.getByLabelText('A user name or a role'),
      'admin',
    )
    const result = screen.getByRole('table', { name: 'What admin sees' })
    const rows = within(result).getAllByRole('row')
    expect(rows.map((row) => row.textContent)).toEqual([
      'Reading throughSees',
      'trinoEverything',
      'trino-previewEverything',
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
          policies: [],
          labels: [],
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
          policies: [],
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
    await userEvent.type(
      screen.getByLabelText('A user name or a role'),
      'consumer_a',
    )
    const result = screen.getByRole('table', { name: 'What consumer_a sees' })
    expect(within(result).getAllByRole('row')[1].textContent).toBe(
      'trinoNo access',
    )
  })
})
