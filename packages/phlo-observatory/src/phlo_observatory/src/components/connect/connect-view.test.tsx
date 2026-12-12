// @vitest-environment jsdom
/** The Connect page shows each tool's values and steps, and never a secret. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ConnectView, accessBadge, initialTool } from './connect-view'
import type { ConnectPlan } from '@/lib/data/api/connect'

afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const trino = {
  name: 'trino',
  protocol: 'trino',
  title: 'Trino SQL',
  url: 'https://localhost:10005',
  credential: {
    sign_in: 'password' as const,
    access: 'read' as const,
    user: 'phlo-reader',
    secret: 'TRINO_READER_PASSWORD',
  },
  host: 'localhost',
  port: 10005,
  tls: true,
  properties: { catalog: 'iceberg' },
  ca_file: '.phlo/certs/ca.crt',
  warnings: [],
  hints: [],
}

const plan: ConnectPlan = {
  env: 'dev',
  reader: true,
  query_auth: true,
  problems: [],
  endpoints: [trino],
  clients: [
    {
      name: 'powerbi',
      title: 'Power BI',
      category: 'bi',
      protocols: ['trino'],
      description: 'Reports and dashboards.',
      docs_url: 'https://example.com/powerbi',
      unavailable: null,
      recipe: {
        endpoint: 'trino',
        steps: ['Install the driver.', 'Choose Get Data > Starburst.'],
        fields: [
          { label: 'Server', value: 'localhost:10005' },
          { label: 'Password', value: '<TRINO_READER_PASSWORD>' },
        ],
        snippet: null,
        snippet_language: null,
        notes: ['Refresh needs a gateway.'],
        secrets: ['TRINO_READER_PASSWORD'],
      },
    },
    {
      name: 'duckdb',
      title: 'DuckDB',
      category: 'engine',
      protocols: ['iceberg_rest'],
      description: 'Read tables from DuckDB.',
      docs_url: null,
      unavailable: 'this stack has no Iceberg REST catalogue',
      recipe: null,
    },
  ],
}

describe('ConnectView', () => {
  it('opens on the first tool that can connect', () => {
    expect(initialTool(plan, undefined)?.name).toBe('powerbi')
    expect(initialTool(plan, 'duckdb')?.name).toBe('duckdb')
    expect(initialTool(plan, 'nope')?.name).toBe('powerbi')
  })

  it('labels read-only access as safe and write access as a warning', () => {
    expect(accessBadge(trino)).toEqual({
      label: 'Read-only as phlo-reader',
      variant: 'ok',
    })
    expect(
      accessBadge({
        ...trino,
        credential: {
          sign_in: 'none',
          access: 'write',
          user: null,
          secret: null,
        },
      }),
    ).toEqual({ label: 'No sign-in · can change data', variant: 'warn' })
    // A read-only catalogue needs no sign-in to be read-only.
    expect(
      accessBadge({
        ...trino,
        credential: {
          sign_in: 'none',
          access: 'read',
          user: null,
          secret: null,
        },
      }),
    ).toEqual({ label: 'Read-only', variant: 'ok' })
  })

  it('shows values, steps and how to get the password', () => {
    render(<ConnectView plan={plan} selected={undefined} onSelect={vi.fn()} />)
    expect(screen.getByRole('heading', { name: 'Power BI' })).toBeTruthy()
    expect(screen.getByText('localhost:10005')).toBeTruthy()
    expect(screen.getByText('Choose Get Data > Starburst.')).toBeTruthy()
    expect(screen.getByText('phlo connect powerbi --show-secrets')).toBeTruthy()
    expect(screen.getByText('Read-only as phlo-reader')).toBeTruthy()
  })

  it('explains why a tool cannot connect, and selects tools', async () => {
    const onSelect = vi.fn()
    const { rerender } = render(
      <ConnectView plan={plan} selected={undefined} onSelect={onSelect} />,
    )
    await userEvent.click(screen.getByRole('button', { name: /DuckDB/ }))
    expect(onSelect).toHaveBeenCalledWith('duckdb')
    rerender(<ConnectView plan={plan} selected="duckdb" onSelect={onSelect} />)
    expect(
      screen.getByText(
        'DuckDB cannot connect to this stack: this stack has no Iceberg REST catalogue.',
      ),
    ).toBeTruthy()
  })

  it('scrolls to the picked tool on a narrow screen, not on a wide one', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    const media = (wide: boolean) =>
      vi.fn().mockReturnValue({
        matches: wide,
      }) as unknown as typeof window.matchMedia
    const onSelect = vi.fn()
    window.matchMedia = media(true)
    const { rerender } = render(
      <ConnectView plan={plan} selected="powerbi" onSelect={onSelect} />,
    )
    await userEvent.click(screen.getByRole('button', { name: /DuckDB/ }))
    rerender(<ConnectView plan={plan} selected="duckdb" onSelect={onSelect} />)
    expect(scroll).not.toHaveBeenCalled()
    window.matchMedia = media(false)
    await userEvent.click(screen.getByRole('button', { name: /Power BI/ }))
    expect(scroll).not.toHaveBeenCalled()
    rerender(<ConnectView plan={plan} selected="powerbi" onSelect={onSelect} />)
    expect(scroll).toHaveBeenCalledTimes(1)
  })
})
