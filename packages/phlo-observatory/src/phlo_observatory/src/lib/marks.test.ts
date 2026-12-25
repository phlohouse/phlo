/** Checks what the small drawings say about the last day. */
import { describe, expect, it } from 'vitest'
import {
  failureMarks,
  loadMarks,
  loadsWords,
  rowsTitle,
  runBars,
  serviceMarks,
  serviceMarksWords,
  stepSpan,
  stepTicks,
} from './marks'
import type { HostServices } from './data/api/host'

const now = '2026-12-22T12:00:00Z'
const load = (hour: number, state: 'worked' | 'failed' | 'running') => ({
  run_id: `run-${hour}`,
  state,
  at: `2026-12-22T${String(hour).padStart(2, '0')}:00:00Z`,
  rows: null,
  rows_after: null,
  usual_rows: null,
  unusual: false,
  checks_passed: 0,
  checks_failed: 0,
})
const words = (...loads: Array<ReturnType<typeof load>>) =>
  loadsWords(loads, 'UTC', now)

describe('the last loads', () => {
  it('names the bars after what is known of the rows', () => {
    const wrote = { ...load(8, 'worked'), rows: 5 }
    const counted = { ...load(9, 'worked'), rows_after: 5 }
    expect(rowsTitle([counted])).toBe('Rows after each load')
    expect(rowsTitle([wrote, counted])).toBe('Rows each load wrote')
    expect(rowsTitle([load(8, 'failed')])).toBe('Rows each load wrote')
  })

  it('marks a load that is not as large as usual', () => {
    const quiet = {
      ...load(9, 'worked'),
      rows: 12,
      usual_rows: { low: 900, high: 1100 },
      unusual: true,
    }
    expect(loadMarks([load(8, 'worked'), quiet], 'UTC', now)).toEqual([
      { tone: 'ok', says: expect.stringMatching(/: worked$/) },
      {
        tone: 'warn',
        says: expect.stringMatching(
          /: worked, with 12 rows and not the usual 900 to 1,100$/,
        ),
      },
    ])
  })

  it('says how they went and when the trouble began', () => {
    expect(words()).toBe('No loads in the last 7 days.')
    expect(words(load(1, 'worked'), load(2, 'worked'))).toBe('All 2 worked.')
    expect(words(load(1, 'worked'), load(2, 'failed'), load(3, 'failed'))).toBe(
      '1 worked, then 2 failed in a row since 02:00.',
    )
    expect(words(load(1, 'failed'), load(2, 'worked'))).toBe(
      '1 worked and 1 failed.',
    )
    expect(words(load(1, 'running'))).toBe('None finished.')
    expect(words(load(1, 'worked'))).toBe('It worked.')
    expect(words(load(1, 'failed'))).toBe('It failed.')
  })

  it('gives each load a mark that names its time', () => {
    expect(loadMarks([load(1, 'failed')], 'UTC', now)).toEqual([
      { tone: 'bad', says: '01:00: failed' },
    ])
  })
})

describe('hours and days', () => {
  const steps = { since: '2026-12-21T12:00:00Z', seconds: 3600 }
  const buckets = Array.from({ length: 24 }, (_, hour) => ({
    runs: 10,
    failed: hour === 23 ? 4 : 0,
  }))

  it('leaves the hours without failures empty', () => {
    const marks = failureMarks(buckets, steps, 'UTC')
    expect(marks.filter(({ tone }) => tone === 'bad')).toHaveLength(1)
    expect(marks[23].says).toContain('4 failed')
    expect(runBars(buckets, steps, 'UTC')[23]).toMatchObject({
      value: 10,
      bad: 4,
    })
  })

  it('narrows to the hour of a bar, and never names more than eight', () => {
    expect(stepSpan(steps, 23)).toEqual({
      start: '2026-12-22T11:00:00.000Z',
      end: '2026-12-22T12:00:00.000Z',
    })
    expect(stepTicks(24, steps, 'UTC').map(({ label }) => label)).toEqual([
      '12',
      '15',
      '18',
      '21',
      '00',
      '03',
      '06',
      '09',
    ])
    expect(stepTicks(180, steps, 'UTC').length).toBeLessThanOrEqual(8)
  })
})

describe('a service over the last day', () => {
  type Point = HostServices['items'][number]['history'][number]
  const point = (at: string, mark: Point['mark']): Point => ({
    at,
    mark,
    memory_bytes: null,
    cpu_percent: null,
  })

  it('shows the worst of each hour, and says when nobody looked', () => {
    const marks = serviceMarks(
      [
        point('2026-12-22T10:00:00Z', 'ok'),
        point('2026-12-22T10:30:00Z', 'bad'),
        point('2026-12-22T11:00:00Z', 'ok'),
        // Older than a day.
        point('2026-12-20T11:00:00Z', 'bad'),
      ],
      'UTC',
      '2026-12-22T11:40:00Z',
    )
    expect(marks).toHaveLength(24)
    expect(marks.slice(-2).map(({ tone }) => tone)).toEqual(['bad', 'ok'])
    expect(marks[0].says).toBe('Not looked at')
    expect(serviceMarksWords(marks)).toBe(
      'Not working in 1 hour of the last 24',
    )
    expect(serviceMarksWords([])).toBe('Nothing is known of the last day')
  })
})
