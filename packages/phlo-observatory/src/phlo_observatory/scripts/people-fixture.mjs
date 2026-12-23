/** Who can get in, for the page that says so and the one where an invited person joins. */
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
  assignable: true,
  groups,
  includes: [],
  policies,
})
const member = (subject, roles, more) => ({
  subject,
  email: `${subject}@example.com`,
  principal_type: 'user',
  roles,
  active: true,
  version: 1,
  created_at: at(-40),
  updated_at: at(-3),
  ...more,
})

export function peopleAnswers() {
  const members = [
    member('ada', ['admin']),
    member('grace', ['analyst', 'viewer']),
    member('linus', ['developer'], { active: false }),
  ]
  const invitations = []
  const programs = []
  const roles = {
    assignment_scope: 'installation',
    policy_status: 'available',
    changes: 'possible',
    subjects: [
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
  const signature = (body) => ({
    signature_id: 'signed-1',
    signer_subject: 'ada',
    meaning: body.meaning,
    action: body.action,
    target_type: body.target_type,
    target_id: body.target_id,
    target_version: body.target_version,
    justification: body.justification,
    signed_at: at(0),
    authentication_assurance: 'mfa',
    signature_hash: 'a'.repeat(64),
    consumed_at: null,
  })
  const writes = {
    'POST /api/v1/signatures': signature,
    'POST /api/v1/admin/invitations': ({ email, roles: given }) => {
      const invite = {
        invitation_id: `invite-${invitations.length + 1}`,
        email,
        roles: given,
        status: 'pending',
        invited_by: 'ada',
        expires_at: at(7),
        created_at: at(0),
      }
      invitations.unshift(invite)
      return { ...invite, token }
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
    'POST /api/v1/invitations/accept': () => {
      const [invite] = invitations.splice(0, 1)
      const joined = member('margaret', invite.roles, { email: invite.email })
      members.push(joined)
      return joined
    },
    'PATCH /api/v1/admin/members/grace/roles': ({ roles: given }) =>
      Object.assign(members[1], { roles: given, version: 2 }),
  }
  const reads = {
    '/api/v1/admin/members': () => ({ items: members }),
    '/api/v1/admin/invitations': () => ({ items: invitations }),
    '/api/v1/admin/service-accounts': () => ({ items: programs }),
    '/api/v1/admin/roles': () => roles,
  }
  return (method, url, body) =>
    method === 'GET'
      ? reads[url.pathname]?.()
      : writes[`${method} ${url.pathname}`]?.(JSON.parse(body || '{}'))
}
