// @vitest-environment jsdom
/** Verifies that a job shows every cron that starts it, on the job or on its assets. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import {
  JobSchedules,
  scheduleActionLabel,
  scheduleConfirmation,
} from './schedules'
import type { JobSchedule } from '@/lib/data/api/pipelines'

afterEach(cleanup)

const nightly: JobSchedule = {
  id: 'nightly',
  job_id: 'orders',
  status: 'STOPPED',
  kind: 'schedule',
  cron: '0 2 * * *',
  timezone: 'Europe/London',
  assets: [],
  other_assets: [],
}
const automation: JobSchedule = {
  id: 'cron_sensor',
  job_id: 'orders',
  status: 'RUNNING',
  kind: 'automation',
  cron: null,
  timezone: null,
  assets: [
    {
      asset_id: 'dlt_events',
      cron: '0 6 * * *',
      timezone: 'UTC',
      condition: 'on_cron(0 6 * * *, UTC)',
    },
    { asset_id: 'dlt_orders', cron: null, timezone: null, condition: 'eager' },
  ],
  other_assets: [],
}

describe('job schedules', () => {
  it('lists job schedules and the crons of single assets', () => {
    render(<JobSchedules schedules={[automation, nightly]} />)

    expect(
      screen.getAllByRole('listitem').map((item) => item.textContent),
    ).toEqual([
      'dlt_events: 0 6 * * * (UTC) · On',
      'dlt_orders: eager · On',
      'Every day at 02:00: 0 2 * * * (Europe/London) · Paused',
    ])
  })

  it('says the times once when the schedule is only called after them', () => {
    const often = {
      ...nightly,
      id: 'schedule_0_*~4_*_*_*',
      cron: '0 */4 * * *',
    }
    render(<JobSchedules schedules={[often]} />)
    expect(screen.getByRole('listitem').textContent).toBe(
      '0 */4 * * * (Europe/London) · Paused',
    )
  })

  it('says so when nothing starts the job', () => {
    render(<JobSchedules schedules={[]} />)
    expect(screen.getByText('None configured')).toBeTruthy()
  })

  it('names every asset that pausing an automation stops', () => {
    expect(scheduleConfirmation(automation, 'dev')).toBe(
      'I confirm pausing the automatic runs of 2 assets in dev: dlt_events, dlt_orders.',
    )
    expect(
      scheduleConfirmation(
        { ...automation, other_assets: ['dlt_hourly'] },
        'dev',
      ),
    ).toBe(
      'I confirm pausing the automatic runs of 3 assets in dev: dlt_events, dlt_orders, dlt_hourly.',
    )
    expect(scheduleActionLabel(automation)).toBe('Pause automatic runs')
    expect(scheduleConfirmation(nightly, 'dev')).toBe(
      'I confirm resuming nightly in dev.',
    )
    expect(scheduleActionLabel(nightly)).toBe('Resume nightly')
    expect(scheduleActionLabel({ ...nightly, id: 'schedule_0_6_*_*_*' })).toBe(
      'Resume “Every day at 06:00”',
    )
  })
})
