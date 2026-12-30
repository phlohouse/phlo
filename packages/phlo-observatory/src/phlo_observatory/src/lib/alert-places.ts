/** Checks what someone fills in for a place alerts can go. The installed packages say which. */
import type { AlertField, AlertPlace } from '@/lib/data/api/host'

export type AlertValues = Record<string, string>

const isLink = (text: string) =>
  URL.canParse(text) && ['https:', 'http:'].includes(new URL(text).protocol)

const fits: Record<AlertField['kind'], (value: string) => boolean> = {
  text: (value) => !/\s/.test(value),
  password: () => true,
  link: isLink,
  emails: (value) =>
    value
      .split(',')
      .map((address) => address.trim())
      .filter(Boolean)
      .every((address) => /^[^\s@]+@[^\s@]+$/.test(address)),
  port: (value) =>
    /^\d{1,5}$/.test(value) && Number(value) > 0 && Number(value) < 65536,
}

/** What is filled in, with what a field starts with where nobody changed it. */
export const valuesFor = ({ fields }: AlertPlace, typed: AlertValues) =>
  Object.fromEntries(
    fields.map(({ name, kind, default: start }) => {
      const value = typed[name] ?? start
      return [name, kind === 'password' ? value : value.trim()]
    }),
  )

/** Whether enough is filled in to try it. The package itself has the last word. */
export const isPlaceFilledIn = ({ fields }: AlertPlace, values: AlertValues) =>
  fields.every(({ name, kind, required }) => {
    const value = values[name] ?? ''
    return value ? fits[kind](value) : !required
  })
