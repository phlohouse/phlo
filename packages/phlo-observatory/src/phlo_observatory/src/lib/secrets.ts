/** What to say about passwords and keys: how old they are, and what can be done with each. */
import { ago } from '@/lib/time'
import { are, listed } from '@/lib/words'
import type { MarkTone } from '@/components/ui/marks'
import type { Secret, Secrets } from '@/lib/data/api/secrets'

/** Older than this, a password is worth swapping. */
export const OLD_DAYS = 90
const day = 86_400_000

export const isOld = ({ changed_at }: Secret, now: string) =>
  changed_at !== null &&
  Date.parse(now) - Date.parse(changed_at) > OLD_DAYS * day

/** The key to the backups' bucket is changed where the bucket is chosen. */
/** The two that the guided setup of Ask phlo fills in, and which step does. */
export const stepFor = ({ name }: Pick<Secret, 'name'>) =>
  name === 'PHLO_ASSISTANT_KEY'
    ? 'use'
    : name === 'PHLO_ASSISTANT_CHAT_KEY'
      ? 'chat'
      : null

export const isForBackups = ({ name }: Secret) =>
  name.startsWith('BACKUP_REMOTE_')

export const swappable = (secrets: Array<Secret>) =>
  secrets.filter(({ swap }) => swap === 'yes')

export const age = ({ changed_at }: Secret, now: string) =>
  changed_at ? ago(changed_at, now) : 'Not recorded'

const groupOf = (secret: Secret) => {
  if (!secret.has_value) return 'empty'
  if (secret.made_by === 'you') return 'yours'
  return secret.swap === 'yes' || secret.waits_for.length ? 'phlo' : 'fixed'
}

const groups = [
  { key: 'yours', title: 'Everything else' },
  { key: 'phlo', title: 'Made by phlo' },
  { key: 'fixed', title: 'Made by phlo, and has to stay' },
  { key: 'empty', title: 'Not filled in' },
] as const

/** In the order of the list, without groups that have nothing in them. */
export const grouped = (secrets: Array<Secret>) =>
  groups
    .map((group) => ({
      ...group,
      rows: secrets.filter((secret) => groupOf(secret) === group.key),
    }))
    .filter(({ rows }) => rows.length)

export const markFor = (secret: Secret, now: string): MarkTone => {
  if (!secret.has_value) return 'none'
  return isOld(secret, now) && groupOf(secret) !== 'fixed' ? 'warn' : 'ok'
}

export const whoReads = ({ used_by }: Secret) =>
  used_by.length ? listed(used_by) : 'No service'

/** Why phlo cannot swap one it made. */
export function whyNot({ waits_for, why_not }: Secret) {
  if (waits_for.length)
    return `${listed(waits_for)} ${are(waits_for.length, 'has', 'have')} to run, and work, before phlo can swap this one. See Services.`
  return why_not
}

/** What a swap does to these, one after the other. */
export function whatSwappingDoes(secrets: Array<Secret>) {
  const inside = [...new Set(secrets.flatMap(({ changed_in }) => changed_in))]
  return [
    'phlo makes a new value. It is not shown.',
    ...(inside.length
      ? [`It is changed inside ${listed(inside, inside.length)} first.`]
      : []),
    'The services that read it restart, and so do those that run your code. These pages can go away for a moment.',
    ...new Set(secrets.flatMap(({ effects }) => effects)),
    'phlo checks that everything works. If something does not, the old value comes back everywhere.',
  ]
}

const names = /^[A-Z_][A-Z0-9_]*$/

/** What is wrong with a name for a new key, or null. */
export function nameProblem(name: string, secrets: Array<Secret>) {
  if (!name) return null
  if (!names.test(name))
    return 'Use letters, digits and _. It cannot start with a digit.'
  const there = secrets.find((secret) => secret.name === name)
  if (there?.made_by === 'phlo')
    return 'phlo made this one, so swap it instead.'
  return there?.has_value
    ? 'There is one with this name already. Pick it in the list to change it.'
    : null
}

/** Where they are, in a sentence, and who can read them there. */
export function whereKept({ form, place, people = 1 }: Secrets['kept']) {
  switch (form) {
    case 'encrypted':
      return {
        title: 'Encrypted, in the project',
        more: `In ${place}. ${people === 1 ? 'One key opens' : `${people} keys open`} it, and it is safe to keep in git.`,
      }
    case 'provider':
      return { title: 'In a vault', more: `In ${place}.` }
    case 'absent':
      return {
        title: 'There are none yet',
        more: 'phlo makes them when it starts.',
      }
    default:
      return {
        title: 'In a file on the lakehouse’s computer',
        more: `In ${place}. Only its owner can read it, and git leaves it out. Encrypt it to keep it in git, so that your team has the same passwords.`,
      }
  }
}
