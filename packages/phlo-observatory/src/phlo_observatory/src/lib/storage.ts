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
      oneHistory
        ? 'You cannot go back to those versions after this, or bring back a table that was dropped before then.'
        : 'You cannot go back to those versions, or look at them, after this.',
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

export type MotherDuckForm = {
  database: string
  token: string
  shareKeys: boolean
}

/** Whether enough is filled in to try MotherDuck. */
export const canTryMotherDuck = ({ database, token }: MotherDuckForm) =>
  token !== '' && !/\s/.test(token) && /^([a-z][a-z0-9_]*)?$/.test(database)

/**
 * Keeping the catalogue in MotherDuck. `there` is the database it is in already,
 * where only the token and the keys are new.
 */
export function usingMotherDuck(
  { database, token, shareKeys }: MotherDuckForm,
  there: string | null,
): HostChange {
  const keys = shareKeys
    ? 'It gets the keys of the bucket too, so that it can read the tables itself.'
    : 'It does not get the keys of the bucket, so it cannot read the tables itself.'
  const command = [
    'phlo storage use motherduck',
    ...(database ? [`--database ${database}`] : []),
    ...(shareKeys ? [] : ['--keep-keys']),
  ].join(' ')
  const shared = {
    kind: 'storage.use.motherduck',
    details: { database: database || null, token, share_keys: shareKeys },
    command,
  }
  if (there)
    return {
      ...shared,
      title: 'Give phlo a new token',
      changes: [
        'phlo tries the token first. If that does not work, nothing changes.',
        shareKeys
          ? 'MotherDuck gets the keys of the bucket as they are now.'
          : 'MotherDuck gets no new keys of the bucket.',
        pauseForCatalogue,
      ],
      stays: ['Every table, with its rows and its history.'],
      action: 'Try it and use the token',
      doing: 'Trying the token',
      done: 'phlo uses the new token.',
    }
  return {
    ...shared,
    title: 'Keep the catalogue in MotherDuck',
    changes: [
      'phlo tries the token first. If that does not work, nothing changes.',
      `MotherDuck gets the names, columns and history of the tables. ${keys}`,
      pauseForCatalogue,
      'Queries take some seconds longer, and loads of small tables several times as long, because phlo asks MotherDuck at each step.',
    ],
    stays: [
      'Every table, with its rows and its history.',
      'The files, in your bucket.',
      'DuckDB answers on this computer, as before.',
    ],
    action: 'Try it and move the catalogue',
    doing: 'Moving the catalogue',
    done: 'The catalogue is in MotherDuck.',
  }
}

const pauseForCatalogue =
  'Loads stop meanwhile, and these pages lose their data for a moment.'

/** Bringing the catalogue back from `there` into the project. */
export const leavingMotherDuck = (there: string): HostChange => ({
  kind: 'storage.use.motherduck.back',
  details: {},
  title: 'Bring the catalogue back',
  changes: [
    'The catalogue goes back into the project, with what changed since.',
    'MotherDuck loses the keys of the bucket, and phlo forgets the token.',
    pauseForCatalogue,
  ],
  stays: [
    'Every table, with its rows and its history.',
    'The files, in your bucket.',
    `The database ${there} in MotherDuck. Nothing uses it any more.`,
  ],
  command: 'phlo storage use motherduck --back',
  action: 'Bring it back',
  doing: 'Bringing the catalogue back',
  done: 'The catalogue is in the project again.',
})

export type FilesPlace = 'r2' | 's3' | 'other' | 'here'

export type FilesForm = {
  address: string
  region: string
  endpoint: string
  folder: string
  access: string
  secret: string
}

const needs: Record<FilesPlace, Array<keyof FilesForm>> = {
  r2: ['address', 'access', 'secret'],
  s3: ['address', 'region', 'access', 'secret'],
  other: ['address', 'region', 'endpoint', 'access', 'secret'],
  here: [],
}

/** Whether enough is filled in to try the place. */
export const isFilledIn = (to: FilesPlace, form: FilesForm) =>
  needs[to].every((name) => form[name] && !/\s/.test(form[name])) &&
  !/\s/.test(form.folder)

/** Moving the files of all tables to a bucket, or back into the project. */
export function movingFiles(
  to: FilesPlace,
  form: FilesForm,
  from: string,
): HostChange {
  const shared = {
    title: 'Choose where the files of the tables are',
    action: 'Try it and move the files',
    doing: 'Moving the files',
    done: `The tables use the files in the new place. The old ones are still in ${from}. Delete them when you no longer want them.`,
    stays: [
      'Every table, with its rows and its history.',
      `The files in ${from}. phlo does not delete them.`,
    ],
  }
  const pause =
    'The files are copied while everything runs. For the last part, loads stop and these pages lose their data for a moment.'
  if (to === 'here')
    return {
      ...shared,
      kind: 'storage.use.here',
      details: {},
      changes: [pause, 'phlo forgets the keys of the bucket.'],
      command: 'phlo storage use here',
    }
  const service = to === 'r2' ? 'r2' : 's3'
  const s3 = {
    region: form.region,
    endpoint: to === 'other' ? form.endpoint : null,
  }
  return {
    ...shared,
    kind: `storage.use.${service}`,
    details: {
      address: form.address,
      ...(to === 'r2' ? {} : s3),
      folder: form.folder || null,
      access_key: form.access,
      secret_key: form.secret,
    },
    changes: [
      'phlo tries the bucket first. If that does not work, nothing changes.',
      pause,
      'phlo keeps the keys with the project’s passwords.',
    ],
    command: [
      `phlo storage use ${service}`,
      `--address ${form.address || 'ADDRESS'}`,
      ...(to === 'r2' ? [] : [`--region ${form.region || 'REGION'}`]),
      ...(to === 'other' ? [`--endpoint ${form.endpoint || 'ADDRESS'}`] : []),
      ...(form.folder ? [`--folder ${form.folder}`] : []),
    ].join(' '),
  }
}
