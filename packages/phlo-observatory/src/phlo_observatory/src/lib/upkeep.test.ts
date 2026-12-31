/** Checks the words and the times of what phlo does by itself. */
import { expect, it } from 'vitest'
import {
  cronOf,
  lastTime,
  markOf,
  markOfWatch,
  timingOf,
  troubled,
  updateWords,
} from './upkeep'
import type { UpkeepJob, UpkeepWatch } from './data/api/upkeep'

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
const looked = {
  at: '2027-01-01T02:00:00Z',
  worked: true,
  said: 'The server moved',
  problem_id: 'p1',
}
const watch = (more: Partial<UpkeepWatch> = {}): UpkeepWatch => ({
  name: 'look-into',
  title: 'Look into new problems',
  about: 'Flo finds out what each new problem is.',
  when: '10 minutes after a problem starts, at most 5 a day',
  settings: null,
  lacks: null,
  last: looked,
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
  const broken = watch({ last: { ...looked, worked: false } })
  const watches = [
    broken,
    watch(),
    watch({ when: null, last: { ...looked, worked: false } }),
  ]
  expect(troubled({ jobs, watches })).toEqual([failed, broken])
})

it('marks what it does about problems by how the last one went', () => {
  const marks = [
    watch(),
    watch({ last: { ...looked, worked: false } }),
    watch({ last: null }),
    watch({ lacks: 'assistant' }),
    watch({ when: null }),
  ].map(markOfWatch)
  expect(marks).toEqual(['ok', 'bad', 'none', 'warn', 'none'])
})

it('names a newer phlo by its version when that is another', () => {
  expect(updateWords({ now: '0.20.0', newest: '0.21.0' })).toBe(
    'phlo 0.21.0 is out',
  )
  expect(updateWords({ now: '0.20.0 (aaa)', newest: '0.20.0 (bbb)' })).toBe(
    'There is a newer phlo',
  )
})
