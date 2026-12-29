/** The order of domains, and those that someone chose as theirs, which this browser remembers. */
import { remember, useRemembered } from './remembered'

/** What phlo calls the tables that are in none. */
export const NO_DOMAIN = 'No domain'

/** By name, and what has no domain last. */
export const byDomain = (a: string, b: string) =>
  Number(a === NO_DOMAIN) - Number(b === NO_DOMAIN) || a.localeCompare(b)
export const inOrder = (names: Iterable<string>) => [...names].sort(byDomain)

const key = (env: string) => `phlo:domains:${env}`

const parse = (stored: unknown) =>
  Array.isArray(stored)
    ? stored.filter((domain): domain is string => typeof domain === 'string')
    : []

export const useChosenDomains = (env: string) => useRemembered(key(env), parse)

export const chooseDomains = (env: string, domains: Array<string>) =>
  remember(key(env), domains)
