// @vitest-environment jsdom
/** Checks that one run is tried before hundreds are started again. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { getRunPage, retryReason } from '@/lib/data/api/activity'
import { retryRun } from '@/lib/data/api/pipelines'
import { RetryButtons, RetryProgress, useRetries } from './retry'
import type * as ActivityApi from '@/lib/data/api/activity'
import type * as PipelinesApi from '@/lib/data/api/pipelines'
import type * as React from 'react'

vi.mock('@tanstack/react-router', () => ({
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
  useRouter: () => ({ invalidate: vi.fn(() => Promise.resolve()) }),
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true }),
}))
vi.mock('@/lib/data/api/activity', async (importOriginal) => ({
  ...(await importOriginal<typeof ActivityApi>()),
  getRunPage: vi.fn(),
  retryReason: vi.fn(),
}))
vi.mock('@/lib/data/api/pipelines', async (importOriginal) => ({
  ...(await importOriginal<typeof PipelinesApi>()),
  retryRun: vi.fn(),
}))

function RetryAll(asked: Parameters<typeof useRetries>[0]) {
  const retries = useRetries(asked)
  return (
    <>
      <RetryButtons retries={retries} />
      <RetryProgress env={asked.env} retries={retries} />
    </>
  )
}

const ended = (state: string) =>
  vi
    .mocked(getRunPage)
    .mockResolvedValue({ story: { run: { state } } } as Awaited<
      ReturnType<typeof getRunPage>
    >)
const runs = Array.from({ length: 45 }, (_, index) => `run-${index}`)
const show = () =>
  render(
    <RetryAll
      env="sandbox"
      reasonId="shop-db"
      runIds={runs}
      nameOf={(id) => id.replace('run', 'table')}
    />,
  )

beforeEach(() => {
  sessionStorage.clear()
  vi.mocked(retryRun).mockResolvedValue({ run_id: 'again' })
  vi.mocked(retryReason).mockImplementation(({ data }) =>
    Promise.resolve({
      items: data.run_ids.map((run_id) => ({
        run_id,
        new_run_id: run_id === 'run-7' ? null : `new-${run_id}`,
        problem: run_id === 'run-7' ? 'It is already running.' : null,
      })),
    } as Awaited<ReturnType<typeof retryReason>>),
  )
})
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

describe('running everything a reason stopped again', () => {
  it('keeps calling a run by its name once the page lists newer ones', async () => {
    ended('failed')
    const user = userEvent.setup()
    const page = (run: string, name: string) => (
      <RetryAll
        env="sandbox"
        reasonId="shop-db"
        runIds={[run]}
        nameOf={(id) => (id === run ? name : id)}
      />
    )
    const { rerender } = render(page('run-1', 'export'))
    await user.click(screen.getByRole('button', { name: 'Run it again' }))
    await screen.findByText(/export failed again\./)
    rerender(page('again', 'export'))
    expect(screen.getByText(/export failed again\./)).toBeTruthy()
  })

  it('starts the others in batches once the first one worked', async () => {
    ended('worked')
    const user = userEvent.setup()
    show()
    await user.click(screen.getByRole('button', { name: 'Try one first' }))
    await screen.findByText(/table-0 worked\./)
    expect(retryRun).toHaveBeenCalledOnce()
    await user.click(screen.getByRole('button', { name: 'Run the other 44' }))
    await screen.findByText(/43 runs started/)
    const batches = vi
      .mocked(retryReason)
      .mock.calls.map(([{ data }]) => data.run_ids)
    expect(batches.map((batch) => batch.length)).toEqual([20, 20, 4])
    expect(batches.flat()).toEqual(runs.slice(1))
    expect(screen.getByText('table-7: It is already running.')).toBeTruthy()
  })

  it('leaves the others alone when the first one fails again', async () => {
    ended('failed')
    const user = userEvent.setup()
    show()
    await user.click(screen.getByRole('button', { name: 'Try one first' }))
    await screen.findByText(/table-0 failed again\./)
    expect(retryReason).not.toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Try one again' })).toBeTruthy()
  })

  it('asks with the same key after an answer was lost', async () => {
    vi.mocked(retryRun).mockRejectedValueOnce(new Error('No answer.'))
    ended('worked')
    const user = userEvent.setup()
    show()
    await user.click(screen.getByRole('button', { name: 'Try one first' }))
    expect((await screen.findByRole('alert')).textContent).toBe('No answer.')
    await user.click(screen.getByRole('button', { name: 'Try one first' }))
    await screen.findByText(/table-0 worked\./)
    const keys = vi
      .mocked(retryRun)
      .mock.calls.map(([{ data }]) => data.idempotency_key)
    expect(keys[0]).toBe(keys[1])
  })
})
