/** Small helpers for sentences with numbers and names in them. */

export const number = (value: number) => value.toLocaleString('en-GB')

/** "1 table", "38 tables" */
export const counted = (value: number, one: string, many = `${one}s`) =>
  `${number(value)} ${value === 1 ? one : many}`

/** "3 tables", "1 file", "9 tables and 1 file": `all` counts the exported files as well. */
export const tablesAndFiles = (all: number, files: number) =>
  [
    all > files || !all ? counted(all - files, 'table') : '',
    files ? counted(files, 'file') : '',
  ]
    .filter(Boolean)
    .join(' and ')

/** "is" for one thing, "are" for any other number of them. */
export const are = (value: number, one = 'is', many = 'are') =>
  value === 1 ? one : many

/** The last part of a table's name: what people call it. */
export const tableName = (asset: string) => asset.split('/').at(-1) ?? asset

/** "a", "a and b", "a, b and 3 others" */
export function listed(names: Array<string>, total = names.length) {
  const shown = names.slice(0, total > 3 ? 2 : 3)
  const rest = total - shown.length
  if (rest > 0) return `${shown.join(', ')} and ${counted(rest, 'other')}`
  return shown.length > 1
    ? `${shown.slice(0, -1).join(', ')} and ${shown.at(-1)}`
    : (shown[0] ?? '')
}

/** Which of the project's settings files, in a few words. */
export const settingsFiles = (paths: Array<string>) =>
  paths.length > 2 ? counted(paths.length, 'file') : listed(paths)

/** The words with a capital first letter. */
export const sentence = (words: string) =>
  words.charAt(0).toUpperCase() + words.slice(1)

/** "Sales": who owns something. A user name such as dev_user stays as it is. */
export const ownerName = (owner: string) =>
  /[^\p{L}\s-]/u.test(owner) ? owner : sentence(owner)

const stageNames: Record<string, string> = {
  extract: 'Read the source',
  validate: 'Check the rows',
  write: 'Write the table',
  materialize: 'Build the table',
}
/** What a run does with one table, step by step. */
export const stageName = (name: string) =>
  stageNames[name] ?? sentence(name.replaceAll('_', ' '))

const megabyte = 1024 ** 2

/** 35 MB, or with a limit, 1.2 of 4 GB. */
export function memory(bytes: number, limit: number | null) {
  if (limit === null && bytes < megabyte)
    return bytes ? `${Math.max(1, Math.round(bytes / 1024))} KB` : '0 KB'
  const small = (limit ?? bytes) < 1024 * megabyte
  const unit = small ? megabyte : 1024 * megabyte
  const used = (bytes / unit).toFixed(small ? 0 : 1)
  return `${used}${limit ? ` of ${Number((limit / unit).toFixed(1))}` : ''} ${small ? 'MB' : 'GB'}`
}

/** What an error says. That a thing does not exist arrives as data, and not as an error. */
const messageOf = (error: unknown) => {
  if (error instanceof Error) return error.message
  const data = error !== null && typeof error === 'object' && 'data' in error
  return data && typeof error.data === 'string' ? error.data : undefined
}

/** What browsers say when nothing answers at all. */
const noAnswer = /^(?:Failed to fetch|Load failed|NetworkError\b)/

/** Why something did not work, for the person who asked for it. */
export const errorWords = (error: unknown) => {
  const message = messageOf(error)
  if (message === undefined) return 'It did not work. Try it again.'
  if (noAnswer.test(message))
    return 'Observatory did not answer. It may be starting again, so try it in a moment.'
  // The explanation is enough here; an error without one keeps its reference.
  return message.replace(/(?<!\(\d+\)\.) Reference: \S+$/, '')
}
