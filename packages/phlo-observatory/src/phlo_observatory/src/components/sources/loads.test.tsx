// @vitest-environment jsdom
/** Narrows and reads on through the loads, and says what phlo does not know. */
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { getLoads } from '@/lib/data/api/loads'
import { choose } from '@/test/choose'
import { LoadsInventory } from './loads'
import type { LoadObservation, LoadsPage } from '@/lib/data/api/loads'

vi.mock('@/lib/data/api/loads', () => ({ getLoads: vi.fn() }))

vi.mock('@tanstack/react-router', () => ({
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="#evidence">{children}</a>
  ),
}))
afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})
const base: LoadObservation = {
  id: 'csv-success',
  evidence_kind: 'csv_candidate',
  name: 'lims.csv',
  source: 'Reviewed CSV',
  asset_id: 'dlt_review',
  relation: 'bronze.review',
  status: 'loaded',
  observed_at: null,
  rows: 96,
  rows_basis: 'Verified total of the table on its private copy',
  byte_count: 9774,
  checksum: 'exact-checksum',
  run_id: 'actual-candidate-run',
  job_id: '__ASSET_JOB',
  ref: 'sandbox-upload-owned',
  ref_hash: 'actual-hash',
  snapshot_id: '9007199254740993',
  upload_id: 'own-upload',
  review_version: 2,
  recipe_digest: 'frozen-recipe',
  detail: 'Recorded private receipt; main is separate.',
}
const data: LoadsPage = {
  env: 'sandbox',
  observed_at: '2026-10-22T20:00:00Z',
  truncated: false,
  next_cursor: null,
  limitations: ['Bounded observations; no invented source packages.'],
  items: [
    base,
    {
      ...base,
      id: 'run-failed',
      evidence_kind: 'ingestion_run',
      name: 'Historian',
      source: 'Process historian',
      status: 'run_failure',
      rows: null,
      rows_basis: null,
      byte_count: null,
      checksum: null,
      upload_id: null,
      run_id: 'failed-run',
      detail: 'Run failure does not establish rejected rows.',
    },
  ],
}
const list = () => screen.getByRole('table', { name: 'Loads' })
const find = (words: string) =>
  fireEvent.change(screen.getByLabelText('Find a file, table or run'), {
    target: { value: words },
  })
const fact = (name: string) => screen.getByText(name).nextElementSibling

describe('the list of loads', () => {
  it('reads on through empty pages, keeps what was typed, and tries the same page again', async () => {
    vi.mocked(getLoads)
      .mockResolvedValueOnce({ ...data, items: [], next_cursor: 'scan-next' })
      .mockRejectedValueOnce(new Error('The lakehouse did not answer'))
      .mockResolvedValueOnce({
        ...data,
        items: [{ ...base, id: 'older', name: 'older-results.csv' }],
      })
    render(<LoadsInventory data={{ ...data, next_cursor: 'first-next' }} />)
    find('older')
    expect(await screen.findByText('No load matches.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Show older loads' }))
    await waitFor(() => expect(getLoads).toHaveBeenCalledTimes(1))
    fireEvent.click(
      await screen.findByRole('button', { name: 'Show older loads' }),
    )
    expect((await screen.findByRole('alert')).textContent).toContain(
      'The lakehouse did not answer',
    )
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(
      await within(list()).findByRole('button', { name: 'older-results.csv' }),
    ).toBeTruthy()
    expect(screen.getByText('1 of 3 loads.')).toBeTruthy()
    expect(
      screen.queryByRole('button', { name: 'Show older loads' }),
    ).toBeNull()
    expect(getLoads).toHaveBeenNthCalledWith(2, {
      data: { env: 'sandbox', after: 'scan-next' },
    })
    expect(getLoads).toHaveBeenNthCalledWith(3, {
      data: { env: 'sandbox', after: 'scan-next' },
    })
  })

  it('does not add a late page of one environment to the list of another', async () => {
    let finish!: (page: LoadsPage) => void
    vi.mocked(getLoads).mockReturnValue(
      new Promise((resolve) => {
        finish = resolve
      }),
    )
    const view = render(
      <LoadsInventory data={{ ...data, next_cursor: 'old-cursor' }} />,
    )
    fireEvent.click(screen.getByRole('button', { name: 'Show older loads' }))
    expect(
      screen.getByRole<HTMLButtonElement>('button', { name: 'Reading…' })
        .disabled,
    ).toBe(true)
    view.rerender(
      <LoadsInventory
        data={{
          ...data,
          env: 'qa',
          items: [{ ...base, name: 'qa-results.csv' }],
        }}
      />,
    )
    await act(() =>
      finish({
        ...data,
        items: [{ ...base, id: 'late', name: 'late-old-results.csv' }],
      }),
    )
    expect(screen.getByRole('button', { name: 'qa-results.csv' })).toBeTruthy()
    expect(
      screen.queryByRole('button', { name: 'late-old-results.csv' }),
    ).toBeNull()
    expect(screen.getByText('1 load.')).toBeTruthy()
  })

  it('shows the exact run and snapshot of a file, and the way to the file', () => {
    render(<LoadsInventory data={data} />)
    expect(screen.getByText('9007199254740993')).toBeTruthy()
    expect(screen.getByText('actual-candidate-run')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Open the file' })).toBeTruthy()
    expect(screen.queryByRole('link', { name: 'Open the run' })).toBeNull()
  })

  it('narrows by how it went and by source, and says when a count is not known', async () => {
    render(<LoadsInventory data={data} />)
    await choose('How it went', 'Failed')
    expect(screen.getByText('1 of 2 loads.')).toBeTruthy()
    expect(
      within(list()).queryByRole('button', { name: 'lims.csv' }),
    ).toBeNull()
    expect(screen.getByText('failed-run')).toBeTruthy()
    expect(
      screen
        .getAllByText('Rows')
        .some((name) => name.nextElementSibling?.textContent === 'Not known'),
    ).toBe(true)
    expect(screen.getByRole('link', { name: 'Open the run' })).toBeTruthy()
    await choose('Source', 'Reviewed CSV')
    expect(screen.getByText('No load matches.')).toBeTruthy()
  })

  it('finds a load by its run, and saves only what is shown', async () => {
    const create = vi.fn(() => 'blob:local')
    const revoke = vi.fn()
    vi.stubGlobal('URL', { createObjectURL: create, revokeObjectURL: revoke })
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, 'click')
      .mockImplementation(() => {})
    render(<LoadsInventory data={data} />)
    find('actual-candidate-run')
    expect(await screen.findByText('1 of 2 loads.')).toBeTruthy()
    fireEvent.click(
      screen.getByRole('button', { name: 'Save this list as a file' }),
    )
    expect(create).toHaveBeenCalledTimes(1)
    expect(click).toHaveBeenCalledTimes(1)
    expect(revoke).toHaveBeenCalledWith('blob:local')
    click.mockRestore()
    vi.unstubAllGlobals()
  })

  it('does not show the time of an upload as the time of a load', () => {
    render(
      <LoadsInventory
        data={{
          ...data,
          items: [
            {
              ...base,
              name: 'opaque-receipt',
              upload_filename: 'original-results.csv',
              upload_created_at: '2026-10-20T10:00:00Z',
              upload_actor: 'quality-owner',
            },
          ],
        }}
      />,
    )
    expect(
      screen.getByRole('button', { name: 'original-results.csv' }),
    ).toBeTruthy()
    expect(fact('Uploaded by')?.textContent).toBe('quality-owner')
    expect(fact('Uploaded')?.textContent).toContain('20 Oct')
    expect(
      screen
        .getAllByText('Loaded')
        .some((name) => name.nextElementSibling?.textContent === 'Not known'),
    ).toBe(true)
  })
})
