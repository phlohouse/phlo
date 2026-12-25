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
export function peopleAnswers() {
  const programs = []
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
        [rule('*.read'), rule('dataset.query', 'dataset', 'sales.*')],
      ),
      role(
        'developer',
        ['developers'],
        ['*.read', 'dataset.query', 'run.execute', 'object.write'].map(
          (action) => rule(action),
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
  }
  return (method, url, body) =>
    method === 'GET'
      ? reads[url.pathname]?.()
      : writes[`${method} ${url.pathname}`]?.(JSON.parse(body || '{}'))
}
