/** Checks what the page says each person and role can do. */
import { describe, expect, it } from 'vitest'
import { abilities, everyone, inShort } from './access'
import type {
  AdminAccess,
  AdminRolePolicy,
  AdminRoleView,
} from './data/api/admin'

const rule = (over: Partial<AdminRolePolicy>): AdminRolePolicy => ({
  policy_id: 'one',
  effect: 'allow',
  action: 'dataset.query',
  resource_type: '*',
  resource_id_pattern: '*',
  principal_attribute_names: [],
  resource_attribute_names: [],
  ...over,
})
const role = (...policies: Array<AdminRolePolicy>): AdminRoleView => ({
  name: 'analyst',
  description: null,
  assignable: true,
  groups: [],
  includes: [],
  policies,
})
const can = (...policies: Array<AdminRolePolicy>) =>
  abilities(role(...policies))
    .filter((one) => one.can)
    .map(({ what, where }) => [what, where])

describe('what a role allows', () => {
  it('reads a star as every way to do it', () => {
    expect(can(rule({ action: '*.read' }))).toEqual([
      ['See the tables, runs and logs', null],
      ['Read what the services print', null],
      ['Read the audit log', null],
    ])
  })

  it('leaves out what no environment has when a rule is for one', () => {
    expect(
      can(rule({ action: '*.read', resource_id_pattern: 'env=dev|*' })),
    ).toEqual([['See the tables, runs and logs', 'in dev']])
  })

  it('says where it holds when that is not everywhere', () => {
    expect(
      can(
        rule({ resource_id_pattern: 'env=dev' }),
        rule({ resource_id_pattern: 'env=dev|*' }),
      ),
    ).toEqual([['Ask questions of the data', 'in dev']])
    expect(can(rule({ resource_id_pattern: 'sales.*' }))).toEqual([
      ['Ask questions of the data', 'only some of them'],
    ])
    expect(can(rule({ principal_attribute_names: ['tenant'] }))).toEqual([
      ['Ask questions of the data', 'only some of them'],
    ])
  })

  it('keeps apart who has access and the computer it runs on', () => {
    expect(
      can(rule({ action: 'admin.manage', resource_type: 'host' })),
    ).toHaveLength(1)
    expect(can(rule({ action: '*' }))).toHaveLength(13)
  })

  it('counts nothing that a rule refuses', () => {
    expect(can(rule({ effect: 'deny' }))).toEqual([])
    expect(inShort(role(), true)).toBe('Allows nothing yet')
    expect(inShort(role(), false)).toBe('Its rules are kept somewhere else')
    expect(inShort(role(rule({ action: '*' })), true)).toBe('Everything')
  })
})

describe('everyone with a role', () => {
  it('lets a role from here win over the one in the file', () => {
    const access: AdminAccess = {
      members: [
        {
          subject: 'ada',
          email: 'ada@example.com',
          principal_type: 'user',
          roles: ['viewer'],
          active: true,
          version: 2,
          created_at: '2026-10-01T00:00:00Z',
          updated_at: '2026-10-02T00:00:00Z',
        },
      ],
      invitations: [],
      serviceAccounts: [],
      roleCatalog: {
        assignment_scope: 'installation',
        policy_status: 'available',
        changes: 'possible',
        subjects: [
          { subject: 'ada', kind: 'user', roles: ['admin'] },
          { subject: 'loader', kind: 'service', roles: ['service'] },
        ],
        items: [],
      },
    }
    expect(
      everyone(access).map(({ id, roles, from }) => [id, roles, from]),
    ).toEqual([
      ['person:ada', ['viewer'], 'here'],
      ['program:loader', ['service'], 'file'],
    ])
  })
})
