// @vitest-environment jsdom
/** Checks what the page of an exported file says, and that nothing on it is about a table. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { about, detail, exported, listed, now } from '@/lib/table.fixture'
import { arrival, exportWords, placeWords } from '@/lib/exported'
import { tabOf, tabsOf } from '@/lib/data/api/assets'
import { ExportedOverview } from './exported'
import type * as React from 'react'
import type { Exported } from '@/lib/data/api/assets'
import type { TableAbout } from '@/lib/data/api/tables'

vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))
afterEach(cleanup)

const file = listed({
  asset_id: 'daily_sales_file',
  kind: 'file',
  relation: null,
  layer: null,
})
const stop = {
  reason_id: 'r1',
  title: 'finance_folder could not be written to',
  run_id: 'run-1',
  retrying: false,
}
const open = (change: Partial<Exported> = {}, more: Partial<TableAbout> = {}) =>
  render(
    <ExportedOverview
      asset={detail({ id: 'daily_sales_file', relation: null })}
      exported={exported(change)}
      about={about({ table: file, ...more })}
      env="prod"
    />,
  )

describe('the page of an exported file', () => {
  it('says where it goes, what it is made from and when it was sent', async () => {
    const { container } = open()
    expect(
      screen.getByText(
        'daily_sales.csv, written from gold.daily_sales and sent to finance_folder.',
      ),
    ).toBeTruthy()
    expect(screen.getByText('Sent 09:30')).toBeTruthy()
    expect(screen.getByText('/srv/finance/daily_sales_file')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'gold.daily_sales' })).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('has no rows, columns or owner', () => {
    open()
    for (const words of [/rows/i, /columns/i, /owner/i, /which table/i])
      expect(screen.queryByText(words)).toBeNull()
  })

  it('says why the last one did not go out', () => {
    open({}, { table: { ...file, state: 'stopped' }, stopped_by: stop })
    expect(screen.getByText('No, the last time failed')).toBeTruthy()
    expect(screen.getByRole('link', { name: stop.title })).toBeTruthy()
  })

  it('says that a published one did not go out, and why', () => {
    const [place] = exported().goes_to
    open({
      state: 'failed',
      goes_to: [{ ...place, location: null, error: 'the disk is full' }],
    })
    expect(screen.getByText('No, sending it failed')).toBeTruthy()
    expect(screen.getByText('the disk is full')).toBeTruthy()
    expect(screen.queryByText(/Waiting/)).toBeNull()
    expect(screen.getByText('Send the last one')).toBeTruthy()
  })

  it('does not say Sent for a destination that was named afterwards', () => {
    const [place] = exported().goes_to
    open({ state: 'written', goes_to: [{ ...place, location: null }] })
    expect(screen.getByText('Not sent yet')).toBeTruthy()
    expect(screen.getByText(/not sent to finance_folder/)).toBeTruthy()
    expect(screen.queryByText(/^Sent/)).toBeNull()
    cleanup()
    const added = { ...place, name: 'partner', location: null }
    open({ state: 'written', goes_to: [place, added] })
    expect(screen.getByText('Not everywhere yet')).toBeTruthy()
    expect(screen.getByText(/not sent to partner\./)).toBeTruthy()
  })

  it('says how to send one that stays in the project', () => {
    open({ state: 'written', goes_to: [] })
    expect(screen.getByText('Stays in the project')).toBeTruthy()
    expect(screen.getByText(/name a destination for it/)).toBeTruthy()
  })
})

describe('whether a file arrived', () => {
  const say = (state: Exported['state'], more: Partial<TableAbout> = {}) =>
    arrival(about({ table: file, ...more }), exported({ state }), 'UTC', now)

  it('waits for its run to be published', () => {
    expect(say('waiting').words).toBe('Waiting to go out')
  })
  it('does not claim that one arrived when phlo cannot tell', () => {
    expect(say('unknown').words).toBe('Not known')
  })
  it('says when the first one goes', () => {
    const never = { ...file, state: 'never_loaded', updated_at: null } as const
    expect(
      say('never', { table: never, next_at: '2026-12-22T14:00:00Z' }),
    ).toMatchObject({
      words: 'It was never sent',
      more: 'The first one goes 14:00',
    })
  })
})

describe('words about an exported file', () => {
  it('shows a folder as people type it, and leaves other places alone', () => {
    expect(placeWords('file:///srv/finance')).toBe('/srv/finance')
    expect(placeWords('s3://finance/daily')).toBe('s3://finance/daily')
  })
  it('does not name a table that the export does not', () => {
    expect(exportWords(exported({ made_from: [], goes_to: [] }))).toBe(
      'daily_sales.csv, written and kept in the project.',
    )
  })
  it('has only the parts that a file has', () => {
    expect(tabsOf('file')).toEqual(['overview', 'lineage', 'history'])
    expect(tabOf('file', 'data')).toBe('overview')
    expect(tabOf('table', 'data')).toBe('data')
  })
})
