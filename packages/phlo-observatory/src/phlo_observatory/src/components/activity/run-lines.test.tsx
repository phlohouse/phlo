// @vitest-environment jsdom
/** Checks that a long log opens at the error, and that the rest can be reached. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getRunLines } from '@/lib/data/api/activity'
import { RunLog } from './run-lines'
import type * as ActivityApi from '@/lib/data/api/activity'

vi.mock('@/lib/data/api/activity', async (importOriginal) => ({
  ...(await importOriginal<typeof ActivityApi>()),
  getRunLines: vi.fn(),
}))

const failedAt = 900
const log = Array.from({ length: 1200 }, (_, index) => ({
  number: index + 1,
  at: '2026-12-22T20:10:00.000Z',
  level: index + 1 === failedAt ? ('error' as const) : ('info' as const),
  source: 'orders',
  stage: 'extract',
  text: index + 1 === failedAt ? 'shop-db did not answer' : `row ${index + 1}`,
  detail: null,
}))

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn()
  // What the API does: filter, then take from the side that was asked for.
  vi.mocked(getRunLines).mockImplementation(({ data }) => {
    const said = log.filter(
      (line) =>
        (data.level !== 'problems' || line.level === 'error') &&
        line.text.includes(data.q ?? ''),
    )
    const wanted = said.filter(
      (line) =>
        line.number < (data.before ?? Infinity) &&
        line.number > (data.after ?? 0),
    )
    const items =
      data.before === undefined
        ? wanted.slice(0, data.limit)
        : wanted.slice(-data.limit)
    const from = said.findIndex((line) => line === items[0])
    return Promise.resolve({
      env: data.env,
      run_id: data.run,
      finished: true,
      total: log.length,
      errors: 1,
      warnings: 0,
      matching: said.length,
      first_error: failedAt,
      earlier: Math.max(0, from),
      later: items.length ? said.length - from - items.length : 0,
      items,
    })
  })
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const show = () =>
  render(
    <RunLog
      env="sandbox"
      runId="run-1"
      jobId="job"
      zone="UTC"
      many={false}
      finished
      recorded
      full={false}
      onFull={() => undefined}
    />,
  )
const lines = async () =>
  within(await screen.findByRole('list', { name: 'Log lines' }))

describe('the log of a run', () => {
  it('opens around the error, with the rest one press away', async () => {
    const user = userEvent.setup()
    show()
    await screen.findByText('shop-db did not answer')
    expect((await lines()).getAllByRole('listitem')).toHaveLength(100)
    expect(screen.getByText('1,200 lines, 1 error')).toBeTruthy()
    await user.click(
      screen.getByRole('button', {
        name: 'Show 200 earlier lines (859 hidden)',
      }),
    )
    await screen.findByText('row 660')
    expect((await lines()).getAllByRole('listitem')).toHaveLength(300)
  })

  it('ends where the last line it can show is, whatever its number', async () => {
    const user = userEvent.setup()
    show()
    await screen.findByText('shop-db did not answer')
    await user.click(
      screen.getByRole('button', { name: 'Show 200 later lines' }),
    )
    await user.click(
      await screen.findByRole('button', { name: 'Show 41 later lines' }),
    )
    await screen.findByText('row 1200')
    expect(screen.queryByRole('button', { name: /later lines/ })).toBeNull()
  })

  it('goes from a found line to where it was written', async () => {
    const user = userEvent.setup()
    show()
    await screen.findByText('shop-db did not answer')
    await user.type(
      screen.getByRole('searchbox', { name: 'Search the log' }),
      'row 57',
    )
    await screen.findByText('11 of 1,200 lines')
    await user.click(
      await screen.findByRole('button', {
        name: 'Show line 57 where it was written',
      }),
    )
    await screen.findByText('row 58')
    expect(screen.getByText('row 57')).toBeTruthy()
    expect(Element.prototype.scrollIntoView).toHaveBeenCalled()
  })
})
