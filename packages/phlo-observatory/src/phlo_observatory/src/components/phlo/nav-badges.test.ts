/** Checks the numbers beside the areas in the menu. */
import { expect, it } from 'vitest'
import { activity } from '@/lib/activity.fixture'
import { navBadges } from './nav-badges'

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
