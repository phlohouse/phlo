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
const loaded = (...rows: Array<number | null>) =>
  listed({
    loads: rows.map((count, index) => ({
      run_id: `run-${index}`,
      state: 'worked' as const,
      at: `2026-12-0${index + 1}T06:00:00Z`,
      rows: count,
      checks_passed: 0,
      checks_failed: 0,
    })),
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
  it('says what is usual once enough loads came before', () => {
    expect(rowsLoaded(loaded(5, 6, 7))).toEqual({
      last: 7,
      usual: null,
      odd: false,
    })
    const usual = rowsLoaded(loaded(90, 100, 110, 105))
    expect(usual?.odd).toBe(false)
    expect(usual && usualWords(usual)).toBe(', usually 90 to 110')
    const same = rowsLoaded(loaded(5, 5, 5, 5))
    expect(same && usualWords(same)).toBe(', as always')
    expect(rowsLoaded(loaded(90, 100, 110, 40))?.odd).toBe(true)
    expect(rowsLoaded(loaded(90, 100, 110, 170))?.odd).toBe(true)
    expect(about(131_200)).toBe('131k')
  })

  it('does not pass an older count for that of the newest load', () => {
    expect(rowsLoaded(loaded(5, 6, null))).toBeNull()
    expect(rowsLoaded(loaded())).toBeNull()
  })

  it('puts loads that are not as usual first, and keeps to some teams', () => {
    const fine = { ...loaded(9, 9, 9, 9), asset_id: 'fine' }
    const odd = { ...loaded(9, 9, 9, 1), asset_id: 'odd' }
    const other = { ...odd, asset_id: 'other', team: 'finance' }
    const all = loadedLately([fine, odd, other], null)
    expect(all.tables.map((table) => table.asset_id)).toEqual([
      'odd',
      'other',
      'fine',
    ])
    expect(loadedLately([fine, odd, other], ['finance'])).toMatchObject({
      odd: 1,
      tables: [{ asset_id: 'other' }],
    })
  })
})
