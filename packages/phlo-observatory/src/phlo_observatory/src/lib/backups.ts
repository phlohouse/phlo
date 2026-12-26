/** Says in words how far back a lakehouse can go, and when it is backed up. */
import { moment } from './time'
import type { Tone } from './data/types'
import type { Backup, Backups } from './data/api/backups'

/** The sets someone can go back to, newest first. */
export const usable = (backups: Array<Backup>) =>
  backups.filter(
    (backup) =>
      backup.readable && backup.created_at && backup.checked?.ok !== false,
  )

export function headline(found: Backups, zone: string, now: string) {
  const sets = usable(found.backups)
  const newest = sets.at(0)
  const oldest = sets.at(-1)
  if (!newest?.created_at || !oldest?.created_at)
    return {
      title: 'You cannot go back yet',
      more: 'Make a backup, and you can return the whole lakehouse to how it is now.',
    }
  const checked = newest.checked
    ? 'It was read back, and it is whole.'
    : 'It was not checked yet.'
  return {
    title:
      sets.length === 1
        ? `You can go back to ${moment(newest.created_at, zone, now)}`
        : `You can go back as far as ${moment(oldest.created_at, zone, now)}`,
    more: `The newest backup is from ${moment(newest.created_at, zone, now)}. ${checked}`,
  }
}

/** Why a backup was made. phlo writes these reasons, and people write their own. */
export function why(reason: string | null | undefined) {
  if (!reason || reason === 'manual') return 'Someone asked for it'
  if (reason === 'scheduled') return 'On schedule'
  const upgrade = /^before upgrade .* -> (\S+)$/.exec(reason)
  if (upgrade) return `Before the upgrade to ${upgrade[1]}`
  if (reason.startsWith('before going back to ')) return 'Before going back'
  return reason
}

export type Plan = { at: string; keepDays: number }

const nightly = /^(\d{1,2}) (\d{1,2}) \* \* \*$/

/** The time in a schedule of once a day, or null for any other schedule. */
export function dailyAt(cron: string | undefined) {
  const [, minute, hour] = nightly.exec(cron ?? '') ?? []
  return hour && minute
    ? `${hour.padStart(2, '0')}:${minute.padStart(2, '0')}`
    : null
}

/** The schedule for a time such as 02:30, or null when it is not a time. */
export function cronFor(at: string) {
  const [, hour, minute] = /^(\d{2}):(\d{2})$/.exec(at) ?? []
  return hour && minute ? `${Number(minute)} ${Number(hour)} * * *` : null
}

/** "14 days", or how else old ones go. */
export function kept({ keep_days: days, keep_last: last }: Backups) {
  if (days && last)
    return `Kept for ${days} days, and the newest ${last} always.`
  if (days) return `Kept for ${days} days.`
  if (last) return `The newest ${last} are kept.`
  return 'Old ones are never deleted.'
}

/**
 * Whether the project has a schedule that this computer never ran, so another one may.
 * A computer that ran it before and stopped has lost its backups.
 */
export const isElsewhere = ({ state, installed }: Backups['schedule']) =>
  state === 'never_run' && !installed

/** What is wrong with the schedule, for someone who relies on it. */
export function trouble(
  schedule: Backups['schedule'],
  zone: string,
  now: string,
) {
  if (schedule.problem) return schedule.problem
  if (schedule.state === 'missed')
    return 'The last backup did not happen. The computer was off, or its services were not running.'
  if (schedule.state === 'failed') {
    const at = schedule.last_run?.finished_at
    return `The last backup failed${at ? `, ${moment(at, zone, now)}` : ''}. ${schedule.last_run?.error ?? ''}`.trim()
  }
  return null
}

/** When it was made. The name of its folder says it when the backup itself cannot. */
export const taken = (backup: Backup, zone: string, now: string) =>
  backup.created_at ? moment(backup.created_at, zone, now) : backup.backup_id

/** Whether someone can count on it. */
export function standing(
  { readable, checked }: Backup,
  zone: string,
  now: string,
): { words: string; tone: Tone } {
  if (!readable) return { words: 'It cannot be read', tone: 'bad' }
  if (!checked) return { words: 'Not yet', tone: 'neutral' }
  return checked.ok
    ? { words: `Whole, ${moment(checked.at, zone, now)}`, tone: 'ok' }
    : { words: 'Damaged', tone: 'bad' }
}

/** What a backup brings back, which is less for one that was made before settings were in it. */
export const becomes = ({ has_settings: settings }: Backup) =>
  settings
    ? [
        'Tables, run history, passwords, settings and who may do what become what they were then.',
      ]
    : [
        'Tables, run history and passwords become what they were then.',
        'This backup has no settings in it, so phlo.yaml and who may do what stay as they are now.',
      ]

/** Whether someone typed a table's whole name, such as raw.orders. */
export const isTable = (name: string) => /^[^\s.-][^\s.]*\.[^\s.]+$/.test(name)

/** What a table from a backup may be called beside the one there is now. */
export const nameBeside = (table: string) => (table ? `${table}_backup` : '')
