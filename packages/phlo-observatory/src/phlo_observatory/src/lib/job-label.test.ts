/** Jobs that phlo or its orchestrator named are shown by what they do. */
import { expect, it } from 'vitest'
import { formatJobLabel } from './job-label'

it.each([
  ['schedule_0_6_*_*_*', 'Every day at 06:00'],
  ['schedule_*~5_0_*_*_*', '*/5 0 * * *'],
  ['schedule_orders', 'schedule_orders'],
  ['__ASSET_JOB_3', 'Selected tables'],
])('calls %s %s', (id, label) => {
  expect(formatJobLabel(id)).toBe(label)
})
