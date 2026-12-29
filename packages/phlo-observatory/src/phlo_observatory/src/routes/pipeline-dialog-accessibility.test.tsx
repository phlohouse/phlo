// @vitest-environment jsdom
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { Route } from './_app/pipelines/$jobName'
import type * as React from 'react'

const pipelineData = {
  job: {
    id: 'daily_ingest',
    name: 'Daily load',
    named: true,
    described: false,
    repository_name: 'warehouse',
    description: null,
    domains: ['Analytics'],
    owners: [],
    source: null,
    feeds_batch_release: false,
    selected_assets: [],
    turned_off: [],
  },
  runs: [],
  schedules: [],
  env: 'prod',
  observed_at: '2026-10-02T12:00:00Z',
}

vi.mock('@tanstack/react-router', () => ({
  createFileRoute: () => (options: { component?: React.ComponentType }) => ({
    options,
    useLoaderData: () => pipelineData,
    useSearch: () => ({ env: 'prod' }),
    useNavigate: () => () => Promise.resolve(),
  }),
  getRouteApi: () => ({
    useLoaderData: () => ({
      me: {
        subject: 'pipeline-test',
        principal_type: 'user',
        email: null,
        roles: [],
        permissions: {},
      },
    }),
  }),
  Link: ({ to, children }: { to?: string; children: React.ReactNode }) => (
    <a href={to ?? '/'}>{children}</a>
  ),
  useNavigate: () => () => Promise.resolve(),
  useRouterState: () => undefined,
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
}))

vi.mock('@/lib/data/api/pipelines', async (original) => ({
  ...(await original<object>()),
  getJobPartitions: () =>
    Promise.resolve({
      env: 'prod',
      job_id: 'daily_ingest',
      keys: ['2026-10-01', '2026-09-30'],
      default_key: '2026-10-01',
    }),
}))

afterEach(cleanup)

describe('the current pipeline launch dialog', () => {
  it('names its controls and keeps keyboard focus in the opened dialog', async () => {
    const user = userEvent.setup()
    const PipelinePage = Route.options.component
    if (!PipelinePage)
      throw new Error('PipelinePage is not registered on the route.')
    render(<PipelinePage />)

    const opener = screen.getByRole('button', { name: 'Run' })
    await user.click(opener)
    const dialog = await screen.findByRole('dialog', {
      name: 'Run this job',
    })
    expect(await screen.findByRole('textbox', { name: /^Day/ })).toBeTruthy()
    await waitFor(() =>
      expect(dialog.contains(document.activeElement)).toBe(true),
    )
    const partitionInput = screen.getByRole('textbox', {
      name: /^Day/,
    })
    // The field comes once the days of the job are read, after the dialog took the focus.
    await user.click(partitionInput)
    await user.tab()
    expect(dialog.contains(document.activeElement)).toBe(true)
    expect(document.activeElement).not.toBe(partitionInput)
    await user.tab({ shift: true })
    expect(document.activeElement).toBe(partitionInput)

    const results = await axe(document.body)
    expect(results.violations).toHaveLength(0)

    fireEvent.keyDown(dialog, { key: 'Escape', code: 'Escape' })
    await waitFor(() =>
      expect(document.querySelector('[role="dialog"]')).toBeNull(),
    )
    expect(document.activeElement).toBe(opener)
  })
})
