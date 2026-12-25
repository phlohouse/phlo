// @vitest-environment jsdom
/** The semantic layer explorer asks the API for metrics by shared dimensions. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { choose } from '@/test/choose'
import {
  SemanticLayerView,
  semanticSql,
  sharedDimensions,
} from './semantic-layer'
import type { ReactNode } from 'react'
import type { SemanticCatalog } from '@/lib/data/api/semantic'

const runQuery = vi.hoisted(() => vi.fn())
vi.mock('@/lib/data/api/semantic', () => ({ runSemanticQuery: runQuery }))
vi.mock('@tanstack/react-router', () => ({
  Link: ({ children, to }: { children: ReactNode; to: string }) => (
    <a href={to}>{children}</a>
  ),
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const catalog: SemanticCatalog = {
  env: 'dev',
  configured: true,
  files: ['semantic/shop.yml'],
  models: [
    {
      name: 'orders',
      table: 'marts.orders',
      label: null,
      description: null,
      dimensions: ['status', 'ordered_at'],
      measures: [{ name: 'order_total', label: null, description: null }],
    },
  ],
  metrics: [
    {
      name: 'revenue',
      type: 'simple',
      label: 'Revenue',
      description: null,
      models: ['orders'],
      dimensions: ['status', 'ordered_at', 'region'],
    },
    {
      name: 'refunds',
      type: 'simple',
      label: null,
      description: null,
      models: ['refunds'],
      dimensions: ['region'],
    },
  ],
  dimensions: ['status', 'ordered_at', 'region'].map((name) => ({
    name,
    model: name === 'region' ? 'customers' : 'orders',
    type: name === 'ordered_at' ? ('time' as const) : ('categorical' as const),
    label: null,
    description: null,
    time_granularity: null,
  })),
}

describe('semantic layer explorer', () => {
  it('offers only the dimensions every selected metric can use', () => {
    expect(sharedDimensions(catalog, ['revenue'])).toEqual([
      'status',
      'ordered_at',
      'region',
    ])
    expect(sharedDimensions(catalog, ['revenue', 'refunds'])).toEqual([
      'region',
    ])
  })

  it('writes the same question as semantic SQL', () => {
    expect(
      semanticSql(['revenue'], ['status'], ["region = 'EU'"], '-revenue', 10),
    ).toBe(
      "SELECT status, revenue\nFROM semantic.metrics\nWHERE (region = 'EU')\nORDER BY revenue DESC\nLIMIT 10",
    )
  })

  it('runs the chosen metrics by dimension and grain and shows the rows', async () => {
    const user = userEvent.setup()
    runQuery.mockResolvedValue({
      env: 'dev',
      engine: 'trino',
      dialect: 'trino',
      sql: 'SELECT 1',
      columns: [
        {
          name: 'ordered_at__month',
          kind: 'dimension',
          reference: 'ordered_at__month',
          type: 'timestamp',
          label: null,
          description: null,
        },
        {
          name: 'revenue',
          kind: 'metric',
          reference: 'revenue',
          type: 'double',
          label: null,
          description: null,
        },
      ],
      rows: [{ ordered_at__month: '2026-01-01', revenue: 12.5 }],
      has_more: false,
    })
    render(<SemanticLayerView catalog={catalog} env="dev" />)
    await user.click(screen.getByRole('checkbox', { name: 'ordered_at' }))
    await choose('ordered_at grain', 'month')
    await user.click(screen.getByRole('button', { name: 'Run' }))
    expect(runQuery).toHaveBeenCalledWith({
      data: {
        env: 'dev',
        metrics: ['revenue'],
        dimensions: ['ordered_at__month'],
        where: [],
        order_by: [],
        limit: 100,
      },
    })
    expect(await screen.findByText('1 row from trino')).toBeTruthy()
    expect(screen.getByText('12.5')).toBeTruthy()
  })
})
