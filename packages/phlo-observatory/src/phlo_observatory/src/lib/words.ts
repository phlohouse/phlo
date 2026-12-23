/** Small helpers for sentences with numbers and names in them. */

export const number = (value: number) => value.toLocaleString('en-GB')

/** "1 table", "38 tables" */
export const counted = (value: number, one: string, many = `${one}s`) =>
  `${number(value)} ${value === 1 ? one : many}`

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

/** The words with a capital first letter. */
export const sentence = (words: string) =>
  words.charAt(0).toUpperCase() + words.slice(1)

/** "Shop": team names as headings. A user name such as dev_user stays as it is. */
export const teamName = (team: string) =>
  /[^\p{L}\s-]/u.test(team) ? team : sentence(team)
