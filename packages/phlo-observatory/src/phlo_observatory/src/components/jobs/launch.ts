/** What the dialog that starts a job says about the day, or other partition, to run it for. */
import { are, counted, listed } from '@/lib/words'
import type { JobPartitions } from '@/lib/data/api/jobs'
import type { Read } from '@/components/ui/ready'

const mostNames = 12

/** "It updates 3 tables: a, b, c." What is turned off is left out. */
export function updatesWords(
  names: Array<string>,
  off: ReadonlyArray<string> = [],
): string {
  if (off.length)
    return `${updatesWords(names.filter((name) => !off.includes(name)))} It leaves out ${off.length > 3 ? counted(off.length, 'table') : listed([...off])}, which ${are(off.length)} turned off.`
  const rest = names.length - mostNames
  return `It updates ${counted(names.length, 'table')}: ${names.slice(0, mostNames).join(', ')}${rest > 0 ? ` and ${counted(rest, 'other')}` : ''}.`
}

const isDay = (key: string) => /^\d{4}-\d{2}-\d{2}$/.test(key)

type Asked = {
  /** A job that always loads everything has nothing to ask. */
  shown: boolean
  ready: boolean
  label: string
  example: string
  help: string
  wrong: string | null
  /** The day, or other partition, that the run will be for. */
  runsFor: string | null
}

const plain: Asked = {
  shown: true,
  ready: true,
  label: 'Partition',
  example: 'For example, 2026-08-20',
  help: 'Needed for a job that loads one part at a time, such as a day. Leave it empty for any other job.',
  wrong: null,
  runsFor: null,
}

/** What the field asks for, and what is wrong with what someone typed. */
export function partitionAsked(
  { value, pending }: Pick<Read<JobPartitions>, 'value' | 'pending'>,
  typed: string,
): Asked {
  if (pending) return { ...plain, shown: false, ready: false }
  if (!value?.keys) return { ...plain, runsFor: typed || null }
  if (!value.keys.length) return { ...plain, shown: false }
  return split(value.keys, value.default_key, typed)
}

/** The same for a job that loads one day, or other partition, at a time. */
function split(
  keys: Array<string>,
  unset: string | null,
  typed: string,
): Asked {
  const newest = keys[0]
  const days = isDay(newest)
  const what = days ? 'day' : 'partition'
  const has = `It has ${keys.at(-1)} to ${newest}.`
  const known = typed === '' || keys.includes(typed)
  const empty = unset
    ? `Leave it empty for the newest ${days ? 'whole day' : 'one'}, ${unset}.`
    : `The job loads one ${what} at a time, so say which.`
  return {
    ...plain,
    ready: known && Boolean(typed || unset),
    label: days ? 'Day' : 'Partition',
    example: `For example, ${newest}`,
    help: `${empty} ${has}`,
    wrong: known ? null : `The job has no ${what} ${typed}. ${has}`,
    runsFor: typed || unset,
  }
}
