/** Says in words when phlo does a job of its own, and how it went. */
import { plain } from './upgrades'
import type { MarkTone } from '@/components/ui/marks'
import type { Upkeep, UpkeepJob } from './data/api/upkeep'

/** Those that did not work the last time and still have a time. */
export const troubled = ({ jobs }: Pick<Upkeep, 'jobs'>) =>
  jobs.filter(
    ({ cron, last, elsewhere }) =>
      cron && !elsewhere && last && ['failed', 'refused'].includes(last.state),
  )

/** "phlo 0.21.0 is out", or what to call a newer commit of the same version. */
export const updateWords = ({ now, newest }: NonNullable<Upkeep['update']>) =>
  plain(now) === plain(newest)
    ? 'There is a newer phlo'
    : `phlo ${plain(newest)} is out`

/** The mark of a job in the list. What went wrong once is no news for one that is off. */
export function markOf(job: UpkeepJob): MarkTone {
  if (job.going) return 'now'
  return job.cron && !job.elsewhere ? lastTime(job).tone : 'none'
}

export function lastTime({ last }: Pick<UpkeepJob, 'last'>): {
  tone: MarkTone
  says: string
} {
  switch (last?.state) {
    case undefined:
      return { tone: 'none', says: 'Not yet' }
    case 'done':
      return { tone: 'ok', says: 'It worked' }
    case 'stopped':
      return { tone: 'warn', says: 'Someone stopped it' }
    case 'interrupted':
      return { tone: 'warn', says: 'It was cut off' }
    default:
      return { tone: 'bad', says: 'It did not work' }
  }
}

export type Often = 'day' | 'week' | 'own'
export type Timing = { often: Often; at: string; weekday: string; own: string }

const simple = /^(\d{1,2}) (\d{1,2}) \* \* (\*|[0-7])$/

/** What to fill in for a schedule that is there. */
export function timingOf(cron: string): Timing {
  const [, minute, hour, weekday] = simple.exec(cron) ?? []
  const known = minute !== undefined && hour !== undefined
  return {
    often: !known ? 'own' : weekday === '*' ? 'day' : 'week',
    at: known ? `${hour.padStart(2, '0')}:${minute.padStart(2, '0')}` : '02:00',
    weekday: !weekday || weekday === '*' ? '1' : String(Number(weekday) % 7),
    own: cron,
  }
}

/** The schedule for what someone filled in, or null when something is missing. */
export function cronOf({ often, at, weekday, own }: Timing) {
  if (often === 'own')
    return own.trim().split(/\s+/).length === 5 ? own.trim() : null
  const [, hour, minute] = /^(\d{2}):(\d{2})$/.exec(at) ?? []
  if (!hour || !minute) return null
  return `${Number(minute)} ${Number(hour)} * * ${often === 'day' ? '*' : weekday}`
}
