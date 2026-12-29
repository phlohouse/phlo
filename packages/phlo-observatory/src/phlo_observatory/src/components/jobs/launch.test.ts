/** A run can only be asked for a day that the job has, and says which day it is for. */
import { describe, expect, it } from 'vitest'
import { partitionAsked, updatesWords } from './launch'

const read = (keys: Array<string> | null, unset: string | null = null) => ({
  pending: false,
  failing: false,
  value: { env: 'dev' as const, job_id: 'j', keys, default_key: unset },
})
const days = ['2026-12-24', '2026-12-23', '2026-12-22']

describe('what a run is for', () => {
  it('says which day an empty field means', () => {
    const asked = partitionAsked(read(days, '2026-12-24'), '')
    expect(asked).toMatchObject({
      label: 'Day',
      ready: true,
      runsFor: '2026-12-24',
    })
    expect(asked.help).toContain('newest whole day, 2026-12-24')
  })

  it('refuses a day that the job does not have', () => {
    const asked = partitionAsked(read(days, '2026-12-24'), '2026-13-45')
    expect(asked.ready).toBe(false)
    expect(asked.wrong).toBe(
      'The job has no day 2026-13-45. It has 2026-12-22 to 2026-12-24.',
    )
  })

  it('needs one when nothing picks it', () => {
    expect(partitionAsked(read(days), '').ready).toBe(false)
    expect(partitionAsked(read(days), '2026-12-23').ready).toBe(true)
  })

  it('asks nothing of a job that is not split, and checks nothing it cannot know', () => {
    expect(partitionAsked(read([]), '')).toMatchObject({
      shown: false,
      ready: true,
      runsFor: null,
    })
    expect(partitionAsked(read(null), 'europe')).toMatchObject({
      shown: true,
      ready: true,
      runsFor: 'europe',
    })
  })

  it('names what will be updated', () => {
    expect(updatesWords(['a', 'b'])).toBe('It updates 2 tables: a, b.')
    expect(updatesWords(Array.from({ length: 14 }, () => 't'))).toContain(
      ' and 2 others.',
    )
    expect(updatesWords(['a', 'b', 'c'], ['c'])).toBe(
      'It updates 2 tables: a, b. It leaves out c, which is turned off.',
    )
  })
})
