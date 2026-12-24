/** What the Storage page says about a table, a place on the disk, and tidying. */
import { size } from '@/lib/table-facts'
import { counted } from '@/lib/words'
import type { HostChange } from '@/components/host/change-dialog'
import type { Place, Storage, TableSize } from '@/lib/data/api/storage'

export type Lake = Extract<Storage['lake'], { problem: null }>

export const lakeOf = (found: Storage | null | undefined): Lake | null =>
  found && found.lake.problem === null ? found.lake : null

/** Everything a table takes, its old versions and the notes about it included. */
export const whole = ({ bytes, old_bytes, notes_bytes }: TableSize) =>
  bytes + (old_bytes ?? 0) + (notes_bytes ?? 0)

const worthIt = 10_000_000

/** Whether tidying makes a table faster to read, or gives back space someone would notice. */
export const isUntidy = (table: TableSize) => {
  const gone = table.freeable_bytes ?? 0
  return table.small_files || (gone >= worthIt && gone >= table.bytes / 10)
}

/** The second line of a table in the list. */
export function aboutTable({ files, old_bytes, small_files }: TableSize) {
  if (!files) return 'Too small for files of its own'
  return [
    small_files ? `${counted(files, 'small file')}` : counted(files, 'file'),
    old_bytes ? `${size(old_bytes)} of old versions` : null,
  ]
    .filter(Boolean)
    .join(', ')
}

/** Less than a tenth left: loads start to fail when nothing is. */
export const isNearlyFull = ({ disk }: Storage) =>
  disk.free_bytes < disk.total_bytes / 10

const about: Record<Place['kind'], (place: Place) => string> = {
  service: () => 'What this service keeps',
  backups: () => 'Copies you can go back to',
  upgrades: () => 'So that an upgrade can be undone',
  history: () => 'What happened in runs and on this computer',
  other: () => 'Programs, settings and records of phlo itself',
  leftover: () => 'No service uses it anymore',
  computer: ({ unused_bytes }) =>
    unused_bytes
      ? `${size(unused_bytes)} of it is not used now`
      : 'All of it is in use',
}
export const aboutPlace = (place: Place) => about[place.kind](place)

export const tidyDays = [7, 30, 90, 365]

/** Joining the small files of tables and deleting their old versions. */
export function tidying(
  tables: Array<TableSize>,
  days: number,
  oneHistory: boolean,
): HostChange {
  const [first] = tables
  const one = tables.length === 1 ? first : undefined
  const many = tables.reduce((sum, { files }) => sum + files, 0)
  const names = tables.map(({ table }) => table)
  const what = one ? one.table : counted(tables.length, 'table')
  return {
    kind: 'storage.tidy',
    details: { tables: names, keep_days: days },
    title: `Tidy ${what}`,
    changes: [
      many > tables.length
        ? `The ${counted(many, 'file')} are joined into fewer, larger ones, so questions are answered faster.`
        : 'There are no small files to join.',
      oneHistory
        ? `Versions older than ${counted(days, 'day')} are deleted. All tables here share one history, so this is so for every table.`
        : `Versions older than ${counted(days, 'day')} are deleted.`,
      'You cannot go back to those versions, or look at them, after this.',
    ],
    stays: [
      'Every row, and who can see what.',
      'Loads and questions go on meanwhile.',
    ],
    command: `phlo storage tidy ${names.length > 3 ? 'TABLE…' : names.join(' ')} --keep-days ${days}`,
    action: 'Tidy',
    doing: 'Tidying',
    done: `${what} ${one ? 'is' : 'are'} tidy.${
      // A shared history lets go of files that were joined right away.
      oneHistory || many === tables.length
        ? ''
        : ` The files from before this go once they are ${counted(days, 'day')} old.`
    }`,
  }
}
