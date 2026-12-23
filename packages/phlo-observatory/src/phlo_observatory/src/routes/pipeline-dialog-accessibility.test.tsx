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
    repository_name: 'warehouse',
    description: null,
    domain: 'analytics',
    owners: [],
    source: null,
    feeds_batch_release: false,
    selected_assets: [],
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
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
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
    expect(screen.getByRole('textbox', { name: /^Partition/ })).toBeTruthy()
    await waitFor(() =>
      expect(dialog.contains(document.activeElement)).toBe(true),
    )
    const partitionInput = screen.getByRole('textbox', {
      name: /^Partition/,
    })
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
