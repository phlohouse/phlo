/** Says in words who can do what here: what a role allows, and who has it. */
import type {
  AdminAccess,
  AdminRolePolicy,
  AdminRoleView,
} from './data/api/admin'

/** What people do here, in the order they would ask for it, with the rights each needs. */
const jobs: ReadonlyArray<{
  what: string
  /** Any one of these is enough. */
  actions: ReadonlyArray<string>
  /** Only when the rule is about one of these. */
  about?: ReadonlyArray<string>
  /** It is not kept per environment, so a rule for one environment does not give it. */
  whole?: true
}> = [
  {
    what: 'See the tables, runs and logs',
    actions: ['dataset.read', 'asset.read', 'run.read', 'observability.read'],
  },
  { what: 'Ask questions of the data', actions: ['dataset.query'] },
  { what: 'Run notebooks', actions: ['run.execute'] },
  {
    what: 'Run pipelines, and stop them',
    actions: ['asset.execute', 'run.manage'],
  },
  {
    what: 'Save queries, bring files and suggest changes',
    actions: ['object.write'],
  },
  { what: 'Change data', actions: ['dataset.write'] },
  {
    what: 'Approve and publish tables',
    actions: ['dataset.publish', 'asset.approve'],
  },
  {
    what: 'Describe tables and set their checks',
    actions: ['data_catalog.edit', 'asset.manage'],
  },
  { what: 'Make and merge branches', actions: ['catalog.manage'] },
  {
    what: 'Read what the services print',
    actions: ['audit.read'],
    whole: true,
  },
  {
    what: 'Read the audit log',
    actions: ['admin.read'],
    about: ['admin'],
    whole: true,
  },
  {
    what: 'Change the settings',
    actions: ['settings.manage'],
    whole: true,
  },
  {
    what: 'Decide who has access',
    actions: ['admin.manage'],
    about: ['admin'],
    whole: true,
  },
  {
    what: 'Look after backups, tools and passwords',
    actions: ['admin.manage'],
    about: ['host'],
    whole: true,
  },
]

/** `*.read` stands for every way to read. */
function covers(pattern: string, value: string) {
  const parts = pattern.split('*')
  if (parts.length === 1) return pattern === value
  const [first, last] = [parts[0], parts[parts.length - 1]]
  if (value.length < first.length + last.length) return false
  if (!value.startsWith(first) || !value.endsWith(last)) return false
  let at = first.length
  return parts.slice(1, -1).every((part) => {
    const found = value.indexOf(part, at)
    at = found + part.length
    return found >= 0
  })
}

const conditional = (policy: AdminRolePolicy) =>
  policy.principal_attribute_names.length > 0 ||
  policy.resource_attribute_names.length > 0

/** Where a rule holds: everywhere, in one environment, or for some things only. */
function whereOf(policy: AdminRolePolicy) {
  if (conditional(policy)) return 'some'
  const pattern = policy.resource_id_pattern
  if (['*', 'project', 'project_id=*'].includes(pattern)) return 'all'
  const env = /^env=([^|*]+)(\|\*)?$/.exec(pattern)
  if (env) return `in ${env[1]}`
  return /^[a-z_]+=\*$/.test(pattern) ? 'all' : 'some'
}

export type Ability = {
  what: string
  can: boolean
  /** Where, or on what, when it is not everywhere. */
  where: string | null
}

export function abilities(
  role: Pick<AdminRoleView, 'policies'>,
): Array<Ability> {
  return jobs.map(({ what, actions, about, whole }) => {
    const rules = role.policies.filter(
      (policy) =>
        policy.effect === 'allow' &&
        actions.some((action) => covers(policy.action, action)) &&
        (!about || about.some((type) => covers(policy.resource_type, type))) &&
        !(whole && whereOf(policy).startsWith('in ')),
    )
    const where = [...new Set(rules.map(whereOf))]
    const named = where.filter((one) => one.startsWith('in ')).sort()
    return {
      what,
      can: rules.length > 0,
      where:
        !rules.length || where.includes('all')
          ? null
          : named.length
            ? named.join(', ')
            : 'only some of them',
    }
  })
}

/** What a role comes down to, for a line in a list. */
export function inShort(role: AdminRoleView, known: boolean) {
  if (role.description) return role.description
  if (!known) return 'Its rules are kept somewhere else'
  const can = abilities(role).filter((ability) => ability.can)
  if (!can.length) return 'Allows nothing yet'
  return can.length === jobs.length
    ? 'Everything'
    : `${can[0].what}${can.length > 1 ? `, and ${can.length - 1} more` : ''}`
}

export const roleName = (name: string) =>
  name.charAt(0).toUpperCase() + name.slice(1)

export const rolesInWords = (roles: ReadonlyArray<string>) =>
  roles.length ? roles.map(roleName).join(', ') : 'No role'

export type Person = {
  id: string
  /** What the sign-in service calls them, or their email address. */
  subject: string
  name: string
  roles: Array<string>
  active: boolean
  since: string | null
  /** A program signs in with a token, a person with their account. */
  program: boolean
  /** The version of the token that phlo made, so that it can also take it back. */
  token: number | null
}

/** The one user everybody is while nobody has to sign in. */
const everybody = 'dev_user'

/** Everyone who has a role by name. Others get theirs from their groups. */
export function everyone(access: AdminAccess): Array<Person> {
  const open = access.roleCatalog.changes === 'no_sign_in'
  const accounts = new Map(
    access.serviceAccounts.map((account) => [account.subject, account]),
  )
  const filed = access.roleCatalog.subjects
    .filter(({ subject, kind }) => kind === 'user' || !accounts.has(subject))
    .map(({ subject, kind, roles }): Person => ({
      id: `${kind === 'service' ? 'program' : 'person'}:${subject}`,
      subject,
      name: subject === everybody && open ? 'Everyone' : subject,
      roles,
      active: true,
      since: null,
      program: kind === 'service',
      token: null,
    }))
  const tokens = access.serviceAccounts.map((account): Person => ({
    id: `program:${account.subject}`,
    subject: account.subject,
    name: account.name,
    roles: account.roles,
    active: account.active,
    since: account.created_at,
    program: true,
    token: account.version,
  }))
  return [...filed, ...tokens]
}

export const isEverybody = (person: Person) =>
  person.subject === everybody && person.name !== everybody

type Changes = AdminAccess['roleCatalog']['changes']

/** Without a sign-in everyone is the same admin, who may give out roles too. */
export const canChange = (changes: Changes) =>
  changes === 'possible' || changes === 'no_sign_in'

/** What someone should know before they give out a role here. */
export function standing(changes: Changes) {
  switch (changes) {
    case 'possible':
      return null
    case 'no_sign_in':
      return 'Nobody has to sign in here, so everyone who can open this page is the same admin. The roles that you give others count once people sign in.'
    case 'not_allowed':
      return 'Your role lets you see who has access, but not change it. An admin can.'
    case 'second_factor':
      return 'Changing who has access needs a sign-in with a second factor from the last five minutes, such as a code from your phone. Yours has none. Sign in again with one.'
    case 'not_kept':
      return 'This lakehouse does not keep its roles in access/roles.yaml, so change them where they are kept.'
  }
}
