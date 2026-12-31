/** Checks the words and the times of what phlo does by itself. */
import { expect, it } from 'vitest'
import {
  cronOf,
  lastTime,
  markOf,
  timingOf,
  troubled,
  updateWords,
} from './upkeep'
import type { UpkeepJob } from './data/api/upkeep'

const job = (more: Partial<UpkeepJob> = {}): UpkeepJob => ({
  name: 'backups',
  title: 'Back up the lakehouse',
  about: 'Makes a backup.',
  kind: 'backups.run',
  cron: '0 2 * * *',
  when: 'every day at 02:00',
  next_at: '2027-01-01T02:00:00Z',
  usual: '0 2 * * *',
  elsewhere: null,
  going: null,
  last: null,
  ...more,
})
const ended = (state: NonNullable<UpkeepJob['last']>['state']) => ({
  last: { job_id: 'a', state, started_at: null, finished_at: null, said: null },
})

it('turns a schedule into what someone fills in, and back', () => {
  for (const cron of ['5 2 * * *', '30 14 * * 3', '*/20 1-4 * * *'])
    expect(cronOf(timingOf(cron))).toBe(cron)
  expect(timingOf('0 7 * * 7')).toMatchObject({ often: 'week', weekday: '0' })
  expect(cronOf({ ...timingOf('5 2 * * *'), at: '' })).toBeNull()
  expect(cronOf({ ...timingOf('* * * * *'), own: 'often' })).toBeNull()
})

it('says how a job stands', () => {
  expect(lastTime(job())).toEqual({ tone: 'none', says: 'Not yet' })
  expect(lastTime(job(ended('done'))).says).toBe('It worked')
  const failed = job(ended('failed'))
  expect(markOf(failed)).toBe('bad')
  expect(markOf({ ...failed, cron: null })).toBe('none')
  expect(markOf({ ...failed, elsewhere: 'The machine does it.' })).toBe('none')
  expect(markOf({ ...failed, going: 'a' })).toBe('now')
  const tones = (['done', 'stopped', 'interrupted'] as const).map((state) =>
    markOf(job(ended(state))),
  )
  expect(tones).toEqual(['ok', 'warn', 'warn'])
})

it('brings up only what fails and is still wanted here', () => {
  const failed = job(ended('failed'))
  const jobs = [
    failed,
    job(ended('stopped')),
    job({ ...ended('failed'), cron: null }),
    job({ ...ended('failed'), elsewhere: 'The machine shed makes them.' }),
  ]
  expect(troubled({ jobs })).toEqual([failed])
})

it('names a newer phlo by its version when that is another', () => {
  expect(updateWords({ now: '0.20.0', newest: '0.21.0' })).toBe(
    'phlo 0.21.0 is out',
  )
  expect(updateWords({ now: '0.20.0 (aaa)', newest: '0.20.0 (bbb)' })).toBe(
    'There is a newer phlo',
  )
})
