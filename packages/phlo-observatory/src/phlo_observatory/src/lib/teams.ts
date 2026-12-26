/** The teams that someone chose as theirs, which this browser remembers. */
import { remember, useRemembered } from './remembered'

const key = (env: string) => `phlo:teams:${env}`

const parse = (stored: unknown) =>
  Array.isArray(stored)
    ? stored.filter((team): team is string => typeof team === 'string')
    : []

export const useChosenTeams = (env: string) => useRemembered(key(env), parse)

export const chooseTeams = (env: string, teams: Array<string>) =>
  remember(key(env), teams)
