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
  built_in: true,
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
    expect(can(rule({ action: '*' }))).toHaveLength(14)
  })

  it('counts nothing that a rule refuses', () => {
    expect(can(rule({ effect: 'deny' }))).toEqual([])
    expect(inShort(role(), true)).toBe('Allows nothing yet')
    expect(inShort(role(), false)).toBe('Its rules are kept somewhere else')
    expect(inShort(role(rule({ action: '*' })), true)).toBe('Everything')
  })
})

describe('everyone with a role', () => {
  it('takes roles from the file, and the names of programs from their tokens', () => {
    const access: AdminAccess = {
      serviceAccounts: [
        {
          subject: 'phlo-service:1',
          name: 'loader',
          roles: ['service'],
          active: true,
          version: 3,
          created_at: '2026-10-01T00:00:00Z',
        },
      ],
      roleCatalog: {
        assignment_scope: 'installation',
        policy_status: 'available',
        changes: 'no_sign_in',
        programs: true,
        needs_reason: false,
        sign_in_page: true,
        subjects: [
          { subject: 'dev_user', kind: 'user', roles: ['admin'] },
          { subject: 'phlo-service:1', kind: 'service', roles: ['service'] },
          { subject: 'other-program', kind: 'service', roles: [] },
        ],
        items: [],
      },
    }
    expect(
      everyone(access).map(({ id, name, token }) => [id, name, token]),
    ).toEqual([
      ['person:dev_user', 'Everyone', null],
      ['program:other-program', 'other-program', null],
      ['program:phlo-service:1', 'loader', 3],
    ])
  })
})
