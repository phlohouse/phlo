/** Checks the numbers beside the areas in the menu. */
import { expect, it } from 'vitest'
import { activity } from '@/lib/activity.fixture'
import { navBadges } from './nav-badges'
import type { Upkeep } from '@/lib/data/api/upkeep'

it('counts what is running beside Runs, after what failed', () => {
  const runs = { worked: 1, failed: 0, running: 2, waiting: 0, cancelled: 0 }
  const badges = navBadges(activity({ runs }), null, null, 0)
  expect(badges.runs?.map(({ says }) => says)).toEqual([
    '2 problems',
    '2 running',
  ])
  const quiet = activity({ runs: { ...runs, running: 0 }, reasons: [] })
  expect(navBadges(quiet, null, null, 0).runs).toEqual([])
})

it('counts a newer phlo, and what phlo could not do by itself', () => {
  const upkeep: Upkeep = {
    running: true,
    enabled: true,
    timezone: 'UTC',
    jobs: [],
    watches: [],
    update: { now: '0.20.0', newest: '0.21.0' },
  }
  const said = (found: Upkeep) =>
    navBadges(null, null, null, 0, found).lakehouse?.map(({ says, page }) => [
      page,
      says,
    ])
  expect(said(upkeep)).toEqual([['/upgrades', 'phlo 0.21.0 is out']])
  const job = {
    name: 'backups',
    title: 'Back up the lakehouse',
    about: '',
    kind: 'backups.run',
    cron: '0 2 * * *',
    when: 'every day at 02:00',
    next_at: null,
    usual: '0 2 * * *',
    elsewhere: null,
    going: null,
    last: {
      job_id: 'a',
      state: 'failed' as const,
      started_at: null,
      finished_at: null,
      said: 'No room.',
    },
  }
  expect(said({ ...upkeep, update: null, jobs: [job] })).toEqual([
    ['/upkeep', 'Back up the lakehouse: it did not work'],
  ])
})
