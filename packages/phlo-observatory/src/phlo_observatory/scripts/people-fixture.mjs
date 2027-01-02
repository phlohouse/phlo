/** Who can get in, for the page that says so. */
const day = 86_400_000
const at = (days) => new Date(Date.now() + days * day).toISOString()

const rule = (action, type = '*', pattern = 'env=staging|*') => ({
  policy_id: `rule-${action}-${type}`,
  effect: 'allow',
  action,
  resource_type: type,
  resource_id_pattern: pattern,
  principal_attribute_names: [],
  resource_attribute_names: [],
})
const role = (name, groups, policies) => ({
  name,
  description: null,
  built_in: true,
  groups,
  includes: [],
  policies,
})
const suspect = (table, column, type, called, why, more) => ({
  table,
  column,
  type,
  kind: called.replaceAll(' ', '_'),
  called,
  confidence: 'likely',
  why,
  looked: false,
  nameable: true,
  ...more,
})

/** Which columns look like personal data. A look at values finds one more. */
function personalAnswers() {
  let looks = 0
  const byName = [
    suspect(
      'raw.customers',
      'email',
      'varchar',
      'email addresses',
      'Its name says so.',
    ),
    suspect(
      'raw.customers',
      'birth_date',
      'date',
      'dates of birth',
      'Its name says so.',
    ),
    suspect(
      'raw.customers',
      'city',
      'varchar',
      'addresses',
      'Its name says so.',
      { confidence: 'maybe' },
    ),
    suspect(
      'staging.stg_orders',
      'customer_name',
      'varchar',
      'names of people',
      'Its name says so.',
    ),
  ]
  const byValue = suspect(
    'raw.till_scans',
    'note',
    'varchar',
    'phone numbers',
    '412 of 420 different values look like phone numbers.',
    { looked: true },
  )
  const cleared = [{ table: 'raw.shops', column: 'phone' }]
  const same = (left, right) =>
    left.table === right.table && left.column === right.column
  const known = []
  let hiddenFrom = null
  return {
    see: (url) => {
      const table = url.searchParams.get('table')
      const about = (one) => !table || one.table === table
      const open = [...byName, ...(looks ? [byValue] : [])].filter(
        (one) => ![...known, ...cleared].some((other) => same(one, other)),
      )
      const tables = table ? 1 : 7
      return {
        env: url.searchParams.get('env'),
        columns: open.filter(about),
        not_personal: cleared.filter(about),
        known: known
          .map((one) => ({ ...one, hidden: hiddenFrom !== null }))
          .filter(about),
        hidden_from: hiddenFrom,
        not_followed: [],
        tables,
        tables_read: looks || table ? tables : 0,
        unread: [],
        look: {
          state: looks ? 'done' : 'never',
          done: 0,
          total: 0,
          finished_at: looks ? at(0) : null,
          message: null,
        },
        can_hide: true,
      }
    },
    look: () => void looks++,
    change: (sql) => {
      for (const [, table, column, does] of sql.matchAll(
        /^ALTER TABLE (\S+) ALTER COLUMN (\S+) (.*);$/gm,
      )) {
        if (does === 'SET LABEL personal')
          known.push(
            { table, column, personal: true, made_from: null },
            {
              table: 'gold.customer_contacts',
              column: `contact_${column}`,
              personal: true,
              made_from: `${table}.${column}`,
            },
          )
        if (does === 'SET NOT PERSONAL DATA') cleared.push({ table, column })
      }
      const roles = /^ALTER LABEL personal HIDE EXCEPT ROLE (.*);$/m.exec(sql)
      if (roles) hiddenFrom = `everyone except role ${roles[1]}`
    },
  }
}

export function peopleAnswers() {
  const programs = []
  const personal = personalAnswers()
  const roles = {
    assignment_scope: 'installation',
    policy_status: 'available',
    changes: 'possible',
    programs: true,
    needs_reason: false,
    sign_in_page: true,
    subjects: [
      { subject: 'ada@example.com', kind: 'user', roles: ['admin'] },
      { subject: 'grace', kind: 'user', roles: ['analyst', 'viewer'] },
      { subject: 'nightly-export', kind: 'service', roles: ['service'] },
    ],
    items: [
      role('admin', ['admin'], [rule('*', '*', '*')]),
      role(
        'analyst',
        ['analysts'],
        [rule('*.read'), rule('table.query', 'table', 'sales.*')],
      ),
      role(
        'developer',
        ['developers'],
        ['*.read', 'table.query', 'run.execute', 'object.write'].map((action) =>
          rule(action),
        ),
      ),
      role('operator', ['operators'], [rule('*.read'), rule('run.execute')]),
      role('service', [], []),
      role('viewer', ['viewers'], [rule('*.read')]),
    ],
  }
  const token = 'fixture-token-that-works-once'
  // Knows only the statements that the browser tests send.
  const change = ({ sql }) => {
    sql.split('\n').forEach(personal.change)
    const [, given, kind, subject] =
      /^GRANT ROLE (\S+) TO (\S+) "?([^";]+)"?;$/.exec(sql) ?? []
    const known = roles.subjects.find((one) => one.subject === subject)
    if (known) known.roles.push(given)
    else if (subject)
      roles.subjects.push({
        subject,
        kind: kind.toLowerCase(),
        roles: [given],
      })
    return { did: ['Done.'], notes: [], files: [] }
  }
  const writes = {
    'POST /api/v1/admin/access': change,
    'POST /api/v1/admin/personal-data/looks': (_, url) => {
      personal.look()
      return personal.see(url)
    },
    'POST /api/v1/admin/service-accounts': ({ name, roles: given }) => {
      const account = {
        subject: `service:${name}`,
        name,
        roles: given,
        active: true,
        version: 1,
        created_at: at(0),
      }
      programs.push(account)
      return { account, token }
    },
  }
  const reads = {
    '/api/v1/admin/service-accounts': () => ({ items: programs }),
    '/api/v1/admin/roles': () => roles,
    '/api/v1/admin/personal-data': personal.see,
  }
  return (method, url, body) =>
    method === 'GET'
      ? reads[url.pathname]?.(url)
      : writes[`${method} ${url.pathname}`]?.(JSON.parse(body || '{}'), url)
}
