/** Writes the SQL for a change of who may do what. The API reads it, as the Query page's. */
import type { AdminRoleView } from './data/api/admin'

const quoted = (name: string) => `"${name.replaceAll('"', '""')}"`

/** Quotes a name only where SQL asks for it, so that the SQL stays easy to read. */
const plain = (name: string) =>
  /^[a-z_][a-z0-9_]{0,62}$/.test(name) && !['all', 'none'].includes(name)
    ? name
    : quoted(name)

const text = (words: string) => `'${words.replaceAll("'", "''")}'`

/** How to hide a column of a table, to change and run on the Query page. */
export const hideSql = (relation: string, column: string) =>
  `ALTER TABLE ${relation} ALTER COLUMN ${plain(column)}\n  SET MASK '***' EXCEPT ROLE admin;`

const relationOf = (name: string) => name.split('.').map(plain).join('.')

const eachColumn = (
  name: string,
  columns: ReadonlyArray<string>,
  does: string,
) =>
  columns
    .map(
      (column) =>
        `ALTER TABLE ${relationOf(name)} ALTER COLUMN ${plain(column)} ${does};`,
    )
    .join('\n')

/** Says that columns are personal, and with `roles` that only those see personal data. */
export const personalSql = (
  columns: ReadonlyArray<{ table: string; column: string }>,
  roles: ReadonlyArray<string> | null,
) =>
  [
    ...columns.map(({ table: name, column }) =>
      eachColumn(name, [column], 'SET LABEL personal'),
    ),
    ...(roles
      ? [
          `ALTER LABEL personal HIDE EXCEPT ROLE ${roles.map(plain).join(', ')};`,
        ]
      : []),
  ].join('\n')

/** Takes back that a column is personal. */
export const notLabelledSql = (name: string, column: string) =>
  eachColumn(name, [column], 'DROP LABEL personal')

/** Shows a column again to everyone who may read its table. */
export const showColumnSql = (name: string, column: string) =>
  eachColumn(name, [column], 'DROP MASK')

export const notPersonalSql = (name: string, columns: ReadonlyArray<string>) =>
  eachColumn(name, columns, 'SET NOT PERSONAL DATA')

/** Has phlo suggest a column again. */
export const maybePersonalSql = (
  name: string,
  columns: ReadonlyArray<string>,
) => eachColumn(name, columns, 'DROP NOT PERSONAL DATA')

export type Receiver = { kind: 'user' | 'service'; subject: string }

const receiver = ({ kind, subject }: Receiver) =>
  `${kind.toUpperCase()} ${plain(subject)}`

export function rolesSql(
  who: Receiver,
  before: ReadonlyArray<string>,
  after: ReadonlyArray<string>,
) {
  const given = after.filter((role) => !before.includes(role))
  const taken = before.filter((role) => !after.includes(role))
  const names = (roles: Array<string>) => roles.map(plain).join(', ')
  return [
    ...(given.length
      ? [`GRANT ROLE ${names(given)} TO ${receiver(who)};`]
      : []),
    ...(taken.length
      ? [`REVOKE ROLE ${names(taken)} FROM ${receiver(who)};`]
      : []),
  ].join('\n')
}

export const removeSql = (who: Receiver) => `DROP ${receiver(who)};`

export type Tables = {
  read: ReadonlyArray<string>
  write: ReadonlyArray<string>
}

/** The tables that a role was given by name: `*`, `gold.*` or `gold.orders`. */
export function tablesOf(role: AdminRoleView): Tables {
  const given = (privilege: string) =>
    role.policies.flatMap(({ policy_id: id, resource_id_pattern: pattern }) =>
      id === `grant-${role.name}-${privilege}-${pattern}` ? [pattern] : [],
    )
  return { read: given('select'), write: given('write') }
}

/** Reads what someone wrote, such as `gold, silver.orders`. A schema alone is all of it. */
export function readTables(words: string): Array<string> {
  const names = words.split(/[\s,;]+/).filter(Boolean)
  return [
    ...new Set(
      names.map((name) =>
        name === '*' || name.includes('.') ? name : `${name}.*`,
      ),
    ),
  ]
}

/** The first thing that is not `*`, a schema, or a schema and a table. */
export const unreadable = (patterns: ReadonlyArray<string>) =>
  patterns.find(
    (pattern) => !/^(\*|[^.*?[\]"]+\.(\*|[^.*?[\]"]+))$/.test(pattern),
  )

/** What was asked for that is not among the tables there are now. */
export function strangers(
  patterns: ReadonlyArray<string>,
  schemas: ReadonlyArray<{ name: string; tables: ReadonlyArray<string> }>,
) {
  const has = new Set(
    schemas.flatMap(({ name, tables }) =>
      [`${name}.*`, ...tables.map((table) => `${name}.${table}`)].map((one) =>
        one.toLowerCase(),
      ),
    ),
  )
  return [...new Set(patterns)].filter(
    (pattern) => pattern !== '*' && !has.has(pattern.toLowerCase()),
  )
}

export const tablesInWords = (patterns: ReadonlyArray<string>) =>
  patterns
    .map((pattern) => (pattern.endsWith('.*') ? pattern.slice(0, -2) : pattern))
    .join(', ')

function on(pattern: string) {
  if (pattern === '*') return 'ALL SCHEMAS'
  const [schema, table] = pattern.split('.')
  return table === '*'
    ? `SCHEMA ${plain(schema)}`
    : `TABLE ${plain(schema)}.${plain(table)}`
}

export function tablesSql(role: string, before: Tables, after: Tables) {
  const lines = (['read', 'write'] as const).flatMap((key) => {
    const privilege = key === 'read' ? 'SELECT' : 'WRITE'
    const given = after[key].filter((one) => !before[key].includes(one))
    const taken = before[key].filter((one) => !after[key].includes(one))
    return [
      ...given.map(
        (one) => `GRANT ${privilege} ON ${on(one)} TO ROLE ${plain(role)};`,
      ),
      ...taken.map(
        (one) => `REVOKE ${privilege} ON ${on(one)} FROM ROLE ${plain(role)};`,
      ),
    ]
  })
  return lines.join('\n')
}

export const newRoleSql = (name: string, about: string, tables: Tables) =>
  [
    `CREATE ROLE ${plain(name)}${about.trim() ? ` COMMENT = ${text(about.trim())}` : ''};`,
    tablesSql(name, { read: [], write: [] }, tables),
  ]
    .filter(Boolean)
    .join('\n')

export const dropRoleSql = (name: string) => `DROP ROLE ${plain(name)};`
