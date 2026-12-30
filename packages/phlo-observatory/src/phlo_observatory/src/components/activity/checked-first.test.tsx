/** A run that worked is not the same as a run that changed the live tables. */
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import { wapPageSchema } from '@/lib/data/api/branches'
import { WapObservations } from './checked-first'
import type * as React from 'react'

vi.mock('@tanstack/react-router', () => ({
  Link: ({
    children,
    params,
    search,
  }: {
    children: React.ReactNode
    params: Record<string, string>
    search: { env: string }
  }) => (
    <a href={`/${Object.values(params)[0]}?env=${search.env}`}>{children}</a>
  ),
  useRouter: () => ({}),
}))

const page = wapPageSchema.parse({
  env: 'prod',
  items: [
    {
      logical_run_id: 'observed-run',
      run_id: 'dagster-run',
      job_id: 'daily',
      status: 'SUCCESS',
      created_at: '2026-10-03T09:11:12Z',
      staging_ref: 'pipeline-run-observed-run',
      catalog_system: 'nessie',
      strategy: 'branch',
      branch_state: 'present',
      branch_hash: '1234567890abcdef',
      report_state: 'missing',
      lifecycle_status: null,
      reported_at: null,
    },
  ],
  scanned_runs: 48,
  scan_limit: 500,
  scan_limited: false,
  catalog_available: true,
})

const shown = (
  data: Partial<typeof page>,
  onReview?: (run: (typeof page.items)[number]) => void,
) =>
  renderToStaticMarkup(
    <WapObservations
      data={{ ...page, ...data }}
      zone="UTC"
      onReview={onReview}
    />,
  )

describe('runs that are checked first', () => {
  it('does not take a run that worked as one that changed the live tables', () => {
    const html = shown({})
    expect(html).toContain('pipeline-run-observed-run')
    expect(html).toContain('It is still there')
    expect(html).toContain('No report')
    expect(html).toContain('A run that worked has not always changed them')
    expect(html).toContain('/daily?env=prod')
    expect(html).toContain('3 Oct, 09:11')
    expect(html).not.toContain('Decide')
  })

  it('names a run by its tables, and does not call a run that is under way live', () => {
    const under = (more: object) =>
      shown({
        items: wapPageSchema.parse({
          ...page,
          items: [
            {
              ...page.items[0],
              report_state: 'verified',
              tables: ['dlt_orders'],
              partition: '2026-10-03',
              ...more,
            },
          ],
        }).items,
      })
    const html = under({ lifecycle_status: 'launched' })
    expect(html).toContain('dlt_orders')
    expect(html).toContain('2026-10-03')
    expect(html).toContain('Not live yet')
    expect(html).not.toContain('bg-ok')
    expect(under({ lifecycle_status: 'promoted' })).toContain('bg-ok')
    const approved = {
      state: 'approved',
      candidate: 'p1',
      required_by: ['asset:dlt_orders'],
      stale: false,
      requested_at: null,
      decided_by: 'maya',
      decided_at: null,
      reason: null,
    }
    expect(
      under({ lifecycle_status: 'promotion_blocked', approval: approved }),
    ).toContain('Approved, not live yet')
    expect(
      under({ lifecycle_status: 'launched', status: 'FAILURE' }),
    ).toContain('Failed')
  })

  it('tells a report it checked from one it can’t trust', () => {
    const run = page.items[0]
    const html = shown({
      items: wapPageSchema.parse({
        ...page,
        items: [
          {
            ...run,
            strategy: 'snapshot',
            branch_state: 'not_applicable',
            branch_hash: null,
            report_state: 'verified',
            lifecycle_status: 'candidates_staged',
            reported_at: '2026-10-03T10:11:12Z',
          },
          {
            ...run,
            run_id: 'other-run',
            report_state: 'invalid',
            lifecycle_status: null,
          },
        ],
      }).items,
    })
    expect(html).toContain('Kept as a snapshot, not as a branch')
    expect(html).toContain('Candidates staged')
    expect(html).toContain('Report can’t be trusted')
    expect(html).toContain('3 Oct, 10:11')
  })

  it('says what it could not look at', () => {
    const html = shown({
      items: [],
      scanned_runs: 500,
      scan_limited: true,
      catalog_available: false,
    })
    expect(html).toContain('phlo looked at the last 500 runs')
    expect(html).toContain('phlo could not read the list of branches')
    expect(html).toContain('None of the last 500 runs')
  })

  it('says what a run waits for, and lets only someone who can decide do so', () => {
    const held = {
      ...page.items[0],
      report_state: 'verified' as const,
      lifecycle_status: 'promotion_blocked',
      failure_reason: 'approval_required',
      approval: {
        state: 'awaiting' as const,
        candidate: 'abc123',
        required_by: ['asset:dlt_orders', 'wap.require_approval'],
        stale: false,
        requested_at: '2026-12-08T06:00:00Z',
        decided_by: null,
        decided_at: null,
        reason: null,
      },
    }
    const html = shown({ items: [held] }, () => {})
    expect(html).toContain('Waits for approval')
    expect(html).toContain('dlt_orders, the whole project')
    expect(html).toContain('Decide')
    const only = shown({ items: [held] })
    expect(only).toContain('Waits for approval')
    expect(only).not.toContain('Decide')
  })

  it('says who decided, when and why', () => {
    const html = shown(
      {
        items: [
          {
            ...page.items[0],
            report_state: 'verified',
            lifecycle_status: 'promotion_blocked',
            failure_reason: 'approval_rejected',
            approval: {
              state: 'rejected',
              candidate: 'abc123',
              required_by: ['asset:dlt_orders'],
              stale: false,
              requested_at: '2026-12-08T06:00:00Z',
              decided_by: 'alice@example.com',
              decided_at: '2026-12-08T07:30:00Z',
              reason: 'Totals do not reconcile',
            },
          },
        ],
      },
      () => {},
    )
    expect(html).toContain('Rejected by')
    expect(html).toContain('alice@example.com, 8 Dec, 07:30')
    expect(html).toContain('Totals do not reconcile')
    expect(html).not.toContain('Decide')
  })
})
