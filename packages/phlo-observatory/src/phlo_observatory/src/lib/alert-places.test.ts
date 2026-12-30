/** Checks that what someone fills in for a place is right before a test is sent there. */
import { describe, expect, it } from 'vitest'
import { alertPlaces } from './alert-places.fixture'
import { isPlaceFilledIn, valuesFor } from './alert-places'

const place = (name: string) => {
  const found = alertPlaces.find((one) => one.name === name)
  if (!found) throw new Error(`No place ${name}`)
  return found
}
const ready = (name: string, typed: Record<string, string>) =>
  isPlaceFilledIn(place(name), valuesFor(place(name), typed))
const mail = { to: 'sam@example.com, jo@example.com', server: 'mail.a.com' }

describe('a place for alerts', () => {
  it('needs nothing when it asks for nothing', () => {
    expect(ready('observatory', {})).toBe(true)
  })

  it('takes a web address, and starts with what the package says', () => {
    expect(ready('carrier-pigeon', { loft: 'https://loft.example.com' })).toBe(
      true,
    )
    expect(ready('carrier-pigeon', { loft: 'ftp://a.b' })).toBe(false)
    expect(valuesFor(place('email'), mail)).toEqual({
      ...mail,
      port: '587',
      password: '',
    })
  })

  it('keeps a password as it was typed', () => {
    const typed = { ...mail, password: ' a b ' }
    expect(valuesFor(place('email'), typed).password).toBe(' a b ')
    expect(ready('email', typed)).toBe(true)
  })

  it.each<Record<string, string>>([
    { to: '' },
    { to: 'sam' },
    { server: 'mail a' },
    { server: '' },
    { port: '0' },
    { port: 'x' },
  ])('waits for what is missing or wrong: %o', (changes) => {
    expect(ready('email', { ...mail, ...changes })).toBe(false)
  })
})
