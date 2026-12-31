/** Checks what someone fills in, such as for a place alerts can go. */
import type { AskedField } from '@/lib/data/api/host'

export type FieldValues = Record<string, string>

const isLink = (text: string) =>
  URL.canParse(text) && ['https:', 'http:'].includes(new URL(text).protocol)

const fits: Record<AskedField['kind'], (value: string) => boolean> = {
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
export const valuesFor = (fields: Array<AskedField>, typed: FieldValues) =>
  Object.fromEntries(
    fields.map(({ name, kind, default: start }) => {
      const value = typed[name] ?? start
      return [name, kind === 'password' ? value : value.trim()]
    }),
  )

/** Whether enough is filled in to try it. phlo itself has the last word. */
export const areFilledIn = (fields: Array<AskedField>, values: FieldValues) =>
  fields.every(({ name, kind, required }) => {
    const value = values[name] ?? ''
    return value ? fits[kind](value) : !required
  })
