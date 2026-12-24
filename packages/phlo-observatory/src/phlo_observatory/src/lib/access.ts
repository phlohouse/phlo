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
  {
    what: 'Run pipelines, and stop them',
    actions: ['run.execute', 'asset.execute', 'run.manage'],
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
    about: ['admin', 'member'],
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
  /** What the sign-in service calls them. */
  subject: string
  name: string
  roles: Array<string>
  /** Roles from here win over the ones in roles.yaml. */
  from: 'here' | 'file'
  active: boolean
  version: number
  email: string | null
  since: string | null
  /** A program signs in with a token, a person with their account. */
  program: boolean
  /** phlo made its token, so it can also take the token back. */
  token: boolean
}

/** The one user everybody is while nobody has to sign in. */
const everybody = 'dev_user'

/** Everyone who has a role by name. Others get theirs from their groups. */
export function everyone(access: AdminAccess): Array<Person> {
  const here: Array<Person> = [
    ...access.members.map((member): Person => ({
      id: `person:${member.subject}`,
      subject: member.subject,
      name: member.email ?? member.subject,
      roles: member.roles,
      from: 'here',
      active: member.active,
      version: member.version,
      email: member.email,
      since: member.updated_at,
      program: member.principal_type !== 'user',
      token: false,
    })),
    ...access.serviceAccounts.map((account): Person => ({
      id: `program:${account.subject}`,
      subject: account.subject,
      name: account.name,
      roles: account.roles,
      from: 'here',
      active: account.active,
      version: account.version,
      email: null,
      since: account.created_at,
      program: true,
      token: true,
    })),
  ]
  const known = new Set(here.map(({ subject }) => subject))
  const open = access.roleCatalog.changes === 'no_sign_in'
  const filed = access.roleCatalog.subjects
    .filter(({ subject }) => !known.has(subject))
    .map(({ subject, kind, roles }): Person => ({
      id: `${kind === 'service' ? 'program' : 'person'}:${subject}`,
      subject,
      name: subject === everybody && open ? 'Everyone' : subject,
      roles,
      from: 'file',
      active: true,
      version: 0,
      email: null,
      since: null,
      program: kind === 'service',
      token: false,
    }))
  return [...here, ...filed]
}

export const isEverybody = (person: Person) =>
  person.subject === everybody && person.name !== everybody

/** Why nobody can get a role on this page now. */
export function whyNot(changes: AdminAccess['roleCatalog']['changes']) {
  switch (changes) {
    case 'possible':
      return null
    case 'no_sign_in':
      return 'Nobody has to sign in here, so everyone who can open this page is the same admin. Ask people to sign in first, then give each of them a role.'
    case 'not_allowed':
      return 'Your role lets you see who has access, but not change it. The rule for that is admin.manage on admin, member and service_account, in .phlo/authorization/policies.yaml.'
    case 'second_factor':
      return 'Giving someone access needs a sign-in with a second factor from the last five minutes, such as a code from your phone. Yours has none. Sign in again with one, or change .phlo/authorization/roles.yaml.'
    case 'not_kept':
      return 'This lakehouse keeps its roles in .phlo/authorization/roles.yaml only. Change them there.'
  }
}
