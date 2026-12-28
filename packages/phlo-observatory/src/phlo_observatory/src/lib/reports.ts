/** Words and names around reports: whom one is for, and what its file is called. */
import { listed } from '@/lib/words'
import type {
  ReportPeople,
  ReportSettings,
  ReportValues,
} from '@/lib/data/api/reports'

const NAME = /^[a-z][a-z0-9_]{0,63}$/

export const isReportName = (name: string) => NAME.test(name)

/** "Sales, week by week" as a file: sales_week_by_week */
export function reportName(title: string, taken: ReadonlyArray<string> = []) {
  const stem =
    title
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, '_')
      .replace(/^[^a-z]+/, '')
      .slice(0, 56)
      .replace(/_+$/, '') || 'report'
  if (!taken.includes(stem)) return stem
  let count = 2
  while (taken.includes(`${stem}_${count}`)) count++
  return `${stem}_${count}`
}

/** What the text says that the report is called. */
export const titleIn = (text: string) =>
  /^title:\s*(["']?)(.+?)\1\s*$/m.exec(text)?.[2] ?? ''

const nobody: ReportPeople = { users: [], roles: [], everyone: false }

/** For its author alone, until that person shares it. */
export const startSettings: ReportSettings = {
  readers: nobody,
  editors: nobody,
  cron: null,
  deliver_to: [],
  pdf: false,
}

/** Whom a report is for, besides its author. */
export function forWhom({ users, roles, everyone }: ReportPeople) {
  if (everyone) return 'Everyone who can sign in here'
  const names = [...users, ...roles.map((role) => `the role ${role}`)]
  return names.length ? listed(names) : 'Only its author and admins'
}

type Value = ReportValues[string]

/** A value as someone types it. The items of a list have commas between them. */
export const typed = (value: Value) =>
  Array.isArray(value) ? value.join(', ') : String(value ?? '')

const oneOf = (text: string, like: Value) =>
  typeof like === 'number' && text.trim() !== '' && !Number.isNaN(Number(text))
    ? Number(text)
    : text

/** What was typed, as the kind of value that the report starts with. */
export function asValue(text: string, start: Value): Value {
  if (Array.isArray(start))
    return text
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean)
      .map((item) => oneOf(item, start.at(0) ?? ''))
  if (typeof start === 'boolean') return text === 'true'
  return oneOf(text, start)
}
