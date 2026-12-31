/** Says when things happened, in the reader's own time zone. */
import * as React from 'react'

const noChange = () => () => undefined
const browserZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone

/** The browser's time zone. The server does not know it, so pages first render in UTC. */
export function useTimeZone() {
  return React.useSyncExternalStore(noChange, browserZone, () => 'UTC')
}

const format = (
  at: string | number,
  timeZone: string,
  options: Intl.DateTimeFormatOptions,
) =>
  new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hourCycle: 'h23',
    ...options,
  }).format(new Date(at))

/** The moment when clocks in a time zone show this hour, on the day it is there now. */
export function atHour(hour: number, zone: string, now = Date.now()) {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: zone,
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: 'numeric',
    minute: 'numeric',
    hourCycle: 'h23',
  })
  const shown = (at: number) => {
    const part = Object.fromEntries(
      parts.formatToParts(at).map(({ type, value }) => [type, Number(value)]),
    )
    return Date.UTC(part.year, part.month - 1, part.day, part.hour, part.minute)
  }
  const wanted = new Date(shown(now)).setUTCHours(hour, 0, 0, 0)
  const near = wanted - (shown(wanted) - wanted)
  // Once more, for a day on which the clocks change.
  return near + wanted - shown(near)
}

/** 20:17 */
export const clock = (at: string | number, zone: string) =>
  format(at, zone, { hour: '2-digit', minute: '2-digit' })

/** 20:17:34.234 */
export const preciseClock = (at: string, zone: string) =>
  format(at, zone, {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    fractionalSecondDigits: 3,
  })

/** 20:17:34 */
export const clockSeconds = (at: string, zone: string) =>
  format(at, zone, { hour: '2-digit', minute: '2-digit', second: '2-digit' })

/** 23 Dec */
export const day = (at: string | number, zone: string) =>
  format(at, zone, { day: 'numeric', month: 'short' })

/** 23 Dec, 20:17 */
export const dayAndClock = (at: string | number, zone: string) =>
  `${day(at, zone)}, ${clock(at, zone)}`

/** 20:17 on the day it is read, 22 Dec, 20:17 on any other. */
export function moment(at: string, zone: string, now: string | number) {
  return day(at, zone) === day(now, zone)
    ? clock(at, zone)
    : dayAndClock(at, zone)
}

/** "at 20:17" on the day it is read, "on 22 Dec at 20:17" on any other. */
export const whenWords = (at: string, zone: string, now: string | number) =>
  day(at, zone) === day(now, zone)
    ? `at ${clock(at, zone)}`
    : `on ${day(at, zone)} at ${clock(at, zone)}`

/** 20 min ago */
export function ago(at: string, now: string) {
  const minutes = Math.max(0, (Date.parse(now) - Date.parse(at)) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${Math.floor(minutes)} min ago`
  if (minutes < 48 * 60) return `${Math.floor(minutes / 60)} h ago`
  return `${Math.floor(minutes / (24 * 60))} days ago`
}

/** 0.4 s, 38 s, 11 min, 2 h 5 min */
export function span(seconds: number) {
  if (seconds < 10) return `${seconds.toFixed(1)} s`
  if (seconds < 90) return `${Math.round(seconds)} s`
  const minutes = Math.round(seconds / 60)
  if (minutes < 60) return `${minutes} min`
  const rest = minutes % 60
  return `${Math.floor(minutes / 60)} h${rest ? ` ${rest} min` : ''}`
}

/** 40 s, 12 min, 5 h, 3 days: how long something has been going on, roughly. */
export function lasting(since: string, now: string) {
  const seconds = Math.max(0, (Date.parse(now) - Date.parse(since)) / 1000)
  if (seconds < 90) return `${Math.round(seconds)} s`
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} min`
  const hours = Math.round(seconds / 3600)
  return hours < 48 ? `${hours} h` : `${Math.round(hours / 24)} days`
}

/** A day that has no time, so no time zone changes which one it is. */
export const dayFormat = (iso: string, options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', { timeZone: 'UTC', ...options }).format(
    new Date(`${iso.slice(0, 10)}T00:00:00Z`),
  )

/** 2 Dec 2026, or the text itself when it is no date. */
export const dateWords = (value: string) =>
  /^\d{4}-\d{2}-\d{2}/.test(value) && !Number.isNaN(Date.parse(value))
    ? dayFormat(value, { day: 'numeric', month: 'short', year: 'numeric' })
    : value
