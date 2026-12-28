/** Checks that the address alerts go to is right before anyone sends a test. */
import { describe, expect, it } from 'vitest'
import { alertAddress, emptyAlertForm } from './alert-address'
import type { AlertForm } from './alert-address'

const email = (changes: Partial<AlertForm> = {}) =>
  alertAddress({
    ...emptyAlertForm,
    place: 'email',
    to: 'sam@example.com, jo@example.com',
    server: 'mail.example.com',
    ...changes,
  })

describe('the address alerts go to', () => {
  it('is a Slack webhook only when it is one of Slack', () => {
    const slack: AlertForm = { ...emptyAlertForm, place: 'slack' }
    const link = 'https://hooks.slack.com/services/T/B/x'
    expect(alertAddress({ ...slack, link })).toBe(link)
    const other = { ...slack, link: 'https://example.com/hook' }
    expect(alertAddress(other)).toBeNull()
    expect(alertAddress({ ...other, place: 'web' })).toBe(other.link)
    expect(
      alertAddress({ ...other, place: 'web', link: 'ftp://a.b' }),
    ).toBeNull()
  })

  it('is a mail server with every receiver', () => {
    expect(email()).toBe(
      'smtp://mail.example.com:587?to=sam%40example.com,jo%40example.com',
    )
    expect(email({ port: '465' })).toMatch(/^smtps:/)
  })

  it('keeps a password with signs in it whole', () => {
    expect(email({ user: 'me@example.com', password: 'a:b/c@d?' })).toContain(
      '//me%40example.com:a%3Ab%2Fc%40d%3F@mail.example.com:587',
    )
  })

  it.each([
    { to: '' },
    { to: 'sam' },
    { server: 'mail.example.com/x' },
    { server: '' },
    { port: '0' },
    { port: 'x' },
  ])('waits for what is missing: %o', (changes) => {
    expect(email(changes)).toBeNull()
  })
})
