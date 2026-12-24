// @vitest-environment jsdom
/** Exercises what stands beside a notebook: its tables, its memory and its runs. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { NotebookSide, shapeWords } from './notebook-side'
import type { ComponentProps, ReactNode } from 'react'

const { lineage } = vi.hoisted(() => ({ lineage: vi.fn() }))
vi.mock('@tanstack/react-router', () => ({
  Link: ({ children, params }: { children: ReactNode; params: object }) => (
    <a href={JSON.stringify(params)}>{children}</a>
  ),
}))
vi.mock('@/lib/data/api/notebook-publish', () => ({
  getNotebookLineage: lineage,
  getNotebookRuns: vi.fn(),
}))
afterEach(cleanup)

const props: ComponentProps<typeof NotebookSide> = {
  env: 'prod',
  path: 'orders.ipynb',
  reads: [],
  variables: [],
  contents: {
    cells: [],
    states: {},
    stale: new Map(),
    selected: null,
    onSelect: vi.fn(),
  },
  schedule: {
    schedule: null,
    runs: null,
    cells: [],
    can: { run: true, schedule: true },
    dirty: false,
    onRun: vi.fn(),
    onChange: vi.fn(),
    projectZone: 'UTC',
  },
}
const variable = (shape: string | null, type = 'DataFrame') => ({
  name: 'x',
  type,
  shape,
  preview: null,
})

describe('beside a notebook', () => {
  it('says how big a value is in words', () => {
    expect(shapeWords(variable('(40, 3)'))).toBe('40 rows, 3 columns')
    expect(shapeWords(variable('(1,)', 'Series'))).toBe('1 value')
    expect(shapeWords(variable(null, 'int'))).toBe('int')
  })

  it('links a table to its page once phlo knows it', async () => {
    lineage.mockResolvedValue({
      items: [{ id: 'orders-asset', relation: 'raw.orders' }],
    })
    render(<NotebookSide {...props} reads={['raw.orders', 'raw.unknown']} />)
    const link = await screen.findByRole('link', { name: 'raw.orders' })
    expect(link.getAttribute('href')).toContain('orders-asset')
    expect(screen.queryByRole('link', { name: 'raw.unknown' })).toBeNull()
    expect(screen.getByText('raw.unknown')).toBeTruthy()
  })

  it('says why its last run failed', () => {
    render(
      <NotebookSide
        {...props}
        schedule={{
          ...props.schedule,
          cells: [
            { id: 'q', kind: 'sql', source: '', name: 'answer', engine: null },
          ],
          runs: {
            schedules_enabled: true,
            items: [
              {
                id: 'r1',
                path: 'orders.ipynb',
                status: 'error',
                trigger: 'schedule',
                message: null,
                started_at: '2026-12-22T06:00:00Z',
                cells: [{ cell_id: 'q', status: 'error', error: 'No table' }],
              } as never,
            ],
          },
        }}
      />,
    )
    expect(screen.getByText(/failed\. answer: No table/)).toBeTruthy()
  })
})
