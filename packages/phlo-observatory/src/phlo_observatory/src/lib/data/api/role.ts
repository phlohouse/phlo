/** The role someone works in: one of theirs, or every role they have. */
import { z } from 'zod'

/** Which role to ask in. Left out, it is the one that all of Observatory works in. */
export const roleSchema = z.string().min(1).max(128).nullable().optional()

/** Read by the server on each request to the Phlo API, so that every page follows it. */
const ROLE_COOKIE = 'phlo_role'

const YEAR = 365 * 24 * 60 * 60

/** Works in one role from now on in this browser, or in all of them again. */
export function keepRole(role: string | null) {
  document.cookie = role
    ? `${ROLE_COOKIE}=${encodeURIComponent(role)}; Path=/; Max-Age=${YEAR}; SameSite=Lax`
    : `${ROLE_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax`
}

/** The role in a Cookie header, or null when every role counts. */
export function roleIn(cookies: string | null | undefined) {
  const found = (cookies ?? '')
    .split('; ')
    .find((item) => item.startsWith(`${ROLE_COOKIE}=`))
  return found ? decodeURIComponent(found.slice(ROLE_COOKIE.length + 1)) : null
}

/** The role that this browser works in. */
export const keptRole = () => roleIn(document.cookie)

/** Whether SQL changes the role in use, which Phlo answers itself. */
export function changesRole(sql: string) {
  return /^use\s+(?:secondary\s+)?roles?\b/i.test(
    sql.replace(/--[^\n]*|\/\*[\s\S]*?\*\//g, ' ').trim(),
  )
}

/**
 * The role of one notebook. Undefined follows the rest of Observatory, and null
 * is every role you have.
 */
export type NotebookRole = string | null | undefined
