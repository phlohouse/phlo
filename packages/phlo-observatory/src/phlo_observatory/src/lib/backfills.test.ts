/** Checks the words for how far a load of many days is, and the command for its rest. */
import { expect, it } from 'vitest'
import { stoppedLoad } from './activity.fixture'
import {
  doneWords,
  goingMark,
  leftWords,
  partKind,
  partsWords,
  percentDone,
  restCommand,
} from './backfills'

const load = stoppedLoad()

it('knows days, weeks and months by where they begin', () => {
  const kind = (first: string, last: string, total: number) =>
    partKind({ first, last, total })
  expect(kind('2025-01-01', '2026-12-26', 725)).toBe('day')
  expect(kind('2025-01-06', '2025-01-27', 4)).toBe('week')
  expect(kind('2025-01-01', '2026-02-01', 14)).toBe('month')
  expect(kind('2025-01-01', '2025-02-01', 2)).toBe('day')
  expect(kind('eu', 'us', 2)).toBe('part')
  expect(partsWords({ first: 'eu', last: 'us', total: 2 })).toBe('2 parts')
})

it('says how far a load is, and 100% only when nothing is left', () => {
  const almost = { ...load.progress, total: 1000, worked: 997, failed: 2 }
  expect(percentDone(almost)).toBe('99%')
  expect(percentDone({ ...almost, worked: 998 })).toBe('100%')
  expect(doneWords(almost)).toBe('997 of 1,000 days, 2 failed')
  expect(goingMark(almost)).toBe('warn')
  expect(goingMark({ ...almost, failed: 0 })).toBe('now')
})

it('rounds the time left, and says nothing while it is not known', () => {
  const left = (left_seconds: number | null) =>
    leftWords({ ...load.progress, left_seconds })
  expect(left(null)).toBe('')
  expect(left(20)).toBe('less than a minute')
  expect(left(60)).toBe('about a minute')
  expect(left(480)).toBe('about 8 min')
})

it('names the days that a stopped load left out in a command', () => {
  expect(restCommand(load)).toBe(
    'phlo backfill --select "dlt_orders,daily_sales" --start-date 2025-03-03 --end-date 2025-03-04',
  )
})

it('gives no command that would load something else', () => {
  const { progress, run } = load
  // Days that someone picked: a range would load those between them too.
  expect(
    restCommand({ ...load, progress: { ...progress, last: '2025-03-09' } }),
  ).toBeNull()
  expect(restCommand({ ...load, run: { ...run, table_count: 40 } })).toBeNull()
  expect(restCommand({ ...load, parts: [] })).toBeNull()
})
