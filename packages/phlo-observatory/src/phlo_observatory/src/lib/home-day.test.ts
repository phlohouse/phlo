/** Checks what Home says about the numbers of the last day. */
import { describe, expect, it } from 'vitest'
import {
  about,
  changeWords,
  dayWords,
  dimensionName,
  loadedLately,
  metricWords,
  rowsLoaded,
  usualWords,
} from './home-day'
import { listed } from './table.fixture'

const days = (...values: Array<number | null>) =>
  values.map((value, index) => ({ day: `2026-12-0${index + 1}`, value }))
const loaded = (
  rows: number | null,
  more: Partial<ReturnType<typeof listed>['loads'][number]> = {},
) =>
  listed({
    loads: [
      {
        run_id: 'run',
        state: 'worked',
        at: '2026-12-01T06:00:00Z',
        rows,
        rows_after: null,
        usual_rows: null,
        unusual: false,
        checks_passed: 0,
        checks_failed: 0,
        ...more,
      },
    ],
  })

describe('metrics', () => {
  it('writes every day of a metric the same way', () => {
    expect(metricWords({ days: days(12, 4312) })(4312)).toBe('4,312')
    expect(metricWords({ days: days(12, 8.5) })(12)).toBe('12.00')
    expect(metricWords({ days: days(120_000.25) })(120_000.25)).toBe('120,000')
    expect(metricWords({ days: days(0.125, 0.5) })(0.125)).toBe('0.125')
  })

  it('compares a day only with the day before it, and only once it is over', () => {
    expect(changeWords(days(100, 63), '2026-12-09')).toBe(
      'Down 37% on the day before',
    )
    expect(changeWords(days(100, 163), '2026-12-09')).toBe(
      'Up 63% on the day before',
    )
    expect(changeWords(days(1000, 1001), '2026-12-09')).toBe(
      'About the same as the day before',
    )
    expect(changeWords(days(100, 3), '2026-12-02')).toBe('So far today')
    expect(changeWords(days(null, 3), '2026-12-09')).toBe('')
    expect(changeWords(days(0, 3), '2026-12-09')).toBe('')
    expect(changeWords(days(3), '2026-12-09')).toBe('')
  })

  it('gives a day its year when that is not this year', () => {
    expect(dayWords('2026-12-24', '2026-12-25')).toBe('24 Dec')
    expect(dayWords('2025-03-14', '2026-12-25')).toBe('14 Mar 2025')
  })

  it('names what a metric is split by', () => {
    expect(dimensionName('customers__home_city', null)).toBe('home city')
    expect(dimensionName('customers__city', 'City')).toBe('City')
  })
})

describe('loads', () => {
  it('says what is usual once phlo knows it', () => {
    expect(rowsLoaded(loaded(7))).toEqual({ last: 7, usual: null, odd: false })
    const usual_rows = { low: 90, high: 110 }
    const usual = rowsLoaded(loaded(105, { usual_rows }))
    expect(usual && usualWords(usual)).toBe(', usually 90 to 110')
    const same = rowsLoaded(loaded(5, { usual_rows: { low: 5, high: 5 } }))
    expect(same && usualWords(same)).toBe(', as always')
    expect(rowsLoaded(loaded(5, { usual_rows, unusual: true }))?.odd).toBe(true)
    expect(about(131_200)).toBe('131k')
  })

  it('takes all rows of a table whose loads do not say what they wrote', () => {
    expect(rowsLoaded(loaded(null, { rows_after: 42 }))?.last).toBe(42)
  })

  it('says nothing when the newest load did not work or said nothing', () => {
    expect(rowsLoaded(loaded(null))).toBeNull()
    expect(rowsLoaded(loaded(5, { state: 'failed' }))).toBeNull()
    expect(rowsLoaded(listed({ loads: [] }))).toBeNull()
  })

  it('puts loads that are not as usual first, and keeps to some domains', () => {
    const fine = { ...loaded(9), asset_id: 'fine' }
    const odd = { ...loaded(1, { unusual: true }), asset_id: 'odd' }
    const other = { ...odd, asset_id: 'other', domain: 'Finance' }
    const all = loadedLately([fine, odd, other], null)
    expect(all.tables.map((table) => table.asset_id)).toEqual([
      'odd',
      'other',
      'fine',
    ])
    expect(loadedLately([fine, odd, other], ['Finance'])).toMatchObject({
      odd: 1,
      tables: [{ asset_id: 'other' }],
    })
  })
})
