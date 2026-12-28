/** The address alerts go to, from what someone fills in. */

export type AlertPlace = 'observatory' | 'slack' | 'email' | 'web'

export type AlertForm = {
  place: AlertPlace
  /** A Slack webhook or another web address. */
  link: string
  /** Who gets the emails, and the mail server that sends them. */
  to: string
  server: string
  port: string
  user: string
  password: string
}

export const emptyAlertForm: AlertForm = {
  place: 'observatory',
  link: '',
  to: '',
  server: '',
  port: '587',
  user: '',
  password: '',
}

const safeLink = (text: string) => {
  const link = URL.canParse(text.trim()) ? new URL(text.trim()) : null
  return link && ['https:', 'http:'].includes(link.protocol) ? link : null
}

/** The address as `phlo alerts on` takes it, or null while something is missing. */
export function alertAddress(form: AlertForm): string | null {
  // Observatory has none.
  if (form.place === 'observatory') return null
  if (form.place !== 'email') {
    const link = safeLink(form.link)
    if (!link) return null
    return form.place === 'slack' && link.hostname !== 'hooks.slack.com'
      ? null
      : link.href
  }
  const to = form.to
    .split(',')
    .map((address) => address.trim())
    .filter(Boolean)
  const server = form.server.trim()
  const port = Number(form.port)
  if (!to.length || !to.every((address) => /^[^\s@]+@[^\s@]+$/.test(address)))
    return null
  if (!/^[A-Za-z0-9.-]+$/.test(server)) return null
  if (!Number.isInteger(port) || port < 1 || port > 65535) return null
  const who = form.user.trim()
    ? `${encodeURIComponent(form.user.trim())}:${encodeURIComponent(form.password)}@`
    : ''
  // 465 is the port that is encrypted from the start; the others change over.
  const scheme = port === 465 ? 'smtps' : 'smtp'
  return `${scheme}://${who}${server}:${port}?to=${to.map(encodeURIComponent).join(',')}`
}
