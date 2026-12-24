// Hours on the clock of a time zone, also on the nights when it changes.

import { describe, expect, it } from 'vitest'
import { atHour, clock } from './time'

describe('an hour on the clock of the project', () => {
  const at = (hour: number, zone: string, now: string) =>
    new Date(atHour(hour, zone, Date.parse(now))).toISOString().slice(0, 16)

  it('is another moment in each time zone', () => {
    expect(at(6, 'UTC', '2026-07-01T12:00Z')).toBe('2026-07-01T06:00')
    expect(at(6, 'Europe/London', '2026-07-01T12:00Z')).toBe('2026-07-01T05:00')
    expect(at(6, 'America/New_York', '2026-07-01T12:00Z')).toBe(
      '2026-07-01T10:00',
    )
  })

  it('is on the day it is there now', () => {
    expect(at(6, 'Asia/Tokyo', '2026-07-01T20:00Z')).toBe('2026-07-01T21:00')
  })

  it('is right on the day the clocks change', () => {
    expect(at(6, 'America/New_York', '2026-03-08T06:30Z')).toBe(
      '2026-03-08T10:00',
    )
    expect(
      clock(
        atHour(6, 'Europe/London', Date.parse('2026-10-25T00:10Z')),
        'Europe/London',
      ),
    ).toBe('06:00')
  })
})
