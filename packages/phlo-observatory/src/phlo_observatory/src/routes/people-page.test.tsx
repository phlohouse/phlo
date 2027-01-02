// @vitest-environment jsdom
/** Verifies that the page says who can get in, and that a change to it is SQL that they see. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { changeAccess, createServiceAccount } from '@/lib/data/api/admin'
import { Route } from './_app/people'
import type * as React from 'react'
import type { AdminAccess } from '@/lib/data/api/admin'

const state: { access: AdminAccess; now: string; pick?: string } = {
  now: '2026-10-10T00:00:00Z',
  access: {
    serviceAccounts: [],
    roleCatalog: {
      assignment_scope: 'installation',
      policy_status: 'available',
      changes: 'possible',
      programs: true,
      needs_reason: false,
      sign_in_page: true,
      subjects: [],
      items: ['admin', 'analyst', 'finance', 'operator', 'viewer'].map(
        (name) => ({
          name,
          description: null,
          built_in: name !== 'finance',
          groups: [],
          includes: [],
          policies:
            name === 'analyst'
              ? [
                  {
                    policy_id: 'ask',
                    effect: 'allow',
                    action: 'table.query',
                    resource_type: '*',
                    resource_id_pattern: '*',
                    principal_attribute_names: [],
                    resource_attribute_names: [],
                  },
                ]
              : [],
        }),
      ),
    },
  },
}

vi.mock('@/lib/data/api/admin', async (original) => ({
  ...(await original<object>()),
  changeAccess: vi.fn(),
  createServiceAccount: vi.fn(),
}))
vi.mock('@/lib/use-pick', () => ({
  usePick: () => ({ open: vi.fn(), back: vi.fn() }),
}))
vi.mock('@/lib/time', async (original) => ({
  ...(await original<object>()),
  useTimeZone: () => 'UTC',
}))
vi.mock('@tanstack/react-router', () => ({
  createFileRoute: () => (options: { component?: React.ComponentType }) => ({
    options,
    useLoaderData: () => state,
    useSearch: () => ({ pick: state.pick }),
  }),
  Link: ({ to, children }: { to?: string; children: React.ReactNode }) => (
    <a href={to ?? '/'}>{children}</a>
  ),
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
  useRouterState: () => 0,
  useSearch: () => ({ env: 'dev' }),
}))
vi.mock('@/lib/data/api/catalog', () => ({
  getReadable: () =>
    Promise.resolve({
      schemas: [{ name: 'gold', tables: ['orders'] }],
      known: [],
      truncated: false,
    }),
}))

const grace = {
  subject: 'grace@example.com',
  kind: 'user' as const,
  roles: ['analyst', 'viewer'],
}
const done = { did: ['Done.'], notes: [], files: [] }

afterEach(() => {
  cleanup()
  state.pick = undefined
  state.access.serviceAccounts = []
  Object.assign(state.access.roleCatalog, {
    changes: 'possible',
    needs_reason: false,
    sign_in_page: true,
    subjects: [],
  })
})

function open() {
  const People = Route.options.component
  if (!People) throw new Error('The page has no component.')
  return render(
    <main>
      <People />
    </main>,
  )
}

const press = (name: string | RegExp) =>
  userEvent.click(screen.getByRole('button', { name }))
const write = (name: string, words: string) =>
  userEvent.type(screen.getByRole('textbox', { name }), words)

describe('people and access', () => {
  it('lists everyone who can get in', async () => {
    state.access.roleCatalog.subjects = [grace]
    state.access.serviceAccounts = [
      {
        subject: 'phlo-service:1',
        name: 'loader',
        roles: ['service'],
        active: true,
        version: 1,
        created_at: '2026-10-01T00:00:00Z',
      },
    ]
    open()
    const names = (list: string) =>
      within(screen.getByRole('list', { name: list }))
        .getAllByRole('button')
        .map((button) => button.textContent)
    expect(names('People')).toEqual(['grace@example.com'])
    expect(names('Programs')).toEqual(['loader'])
    expect(names('Roles')).toHaveLength(5)
    expect(await axe(document.body)).toHaveProperty('violations', [])
  })

  it('lets everyone give out roles while nobody signs in, and says so', async () => {
    Object.assign(state.access.roleCatalog, {
      changes: 'no_sign_in',
      subjects: [{ subject: 'dev_user', kind: 'user', roles: ['admin'] }],
    })
    open()
    expect(screen.getByText(/Nobody has to sign in here/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Everyone' })).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Change the role' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Add someone' })).toHaveProperty(
      'disabled',
      false,
    )
    expect(await axe(document.body)).toHaveProperty('violations', [])
  })

  it('does not offer a sign-in page where phlo cannot add one', () => {
    Object.assign(state.access.roleCatalog, { changes: 'no_sign_in' })
    open()
    expect(screen.getByText('Ask people to sign in')).toBeTruthy()
    expect(document.body.textContent).toContain('services init --auth --force')
    cleanup()
    state.access.roleCatalog.sign_in_page = false
    open()
    expect(document.body.textContent).not.toContain(
      'services init --auth --force',
    )
    expect(document.body.textContent).toContain('runs without containers')
  })

  it('changes nothing for someone who may not', () => {
    state.access.roleCatalog.changes = 'not_allowed'
    open()
    for (const name of ['Add someone', 'Make a role', 'Let a program in'])
      expect(screen.getByRole('button', { name })).toHaveProperty(
        'disabled',
        true,
      )
  })

  it('shows the SQL of a new role for someone, and keeps it after an error', async () => {
    state.access.roleCatalog.subjects = [grace]
    vi.mocked(changeAccess).mockRejectedValueOnce(new Error('It is busy.'))
    open()
    await press('Change the role')
    const change = () => screen.getByRole('button', { name: 'Change it' })
    expect(change()).toHaveProperty('disabled', true)
    await userEvent.click(screen.getByRole('checkbox', { name: /^Operator/ }))
    await userEvent.click(change())
    expect((await screen.findByRole('alert')).textContent).toBe('It is busy.')
    const sql = 'GRANT ROLE operator TO USER "grace@example.com";'
    expect(screen.getByText(sql)).toBeTruthy()
    expect(changeAccess).toHaveBeenCalledWith({ data: { sql, reason: '' } })
    expect(change()).toHaveProperty('disabled', false)
  })

  it('asks why where that has to be kept', async () => {
    Object.assign(state.access.roleCatalog, {
      subjects: [grace],
      needs_reason: true,
    })
    vi.mocked(changeAccess).mockResolvedValueOnce(done)
    open()
    await press('Remove')
    const remove = () =>
      screen.getAllByRole('button', { name: 'Remove' }).at(-1)
    expect(remove()).toHaveProperty('disabled', true)
    await write('Why', 'Left')
    await userEvent.click(remove() as HTMLElement)
    expect(changeAccess).toHaveBeenLastCalledWith({
      data: { sql: 'DROP USER "grace@example.com";', reason: 'Left' },
    })
  })

  it('makes a role with its tables, and says what to know about it', async () => {
    vi.mocked(changeAccess).mockResolvedValueOnce({
      ...done,
      notes: ['Only that file counts.'],
    })
    open()
    await press('Make a role')
    await write('What to call it', 'finance')
    expect(screen.getByText('There is a role finance already.')).toBeTruthy()
    await write('What to call it', '_uk')
    await write('Tables it may read', 'gold, a.b.c')
    expect(screen.getByText(/a.b.c is not a schema or a table/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Make it' })).toHaveProperty(
      'disabled',
      true,
    )
    await write('Tables it may read', '{Backspace}{Backspace}')
    expect(await screen.findByText(/There is no a.b now/)).toBeTruthy()
    await press('Make it')
    expect(changeAccess).toHaveBeenLastCalledWith({
      data: {
        sql: [
          'CREATE ROLE finance_uk;',
          'GRANT SELECT ON SCHEMA gold TO ROLE finance_uk;',
          'GRANT SELECT ON TABLE a.b TO ROLE finance_uk;',
        ].join('\n'),
        reason: '',
      },
    })
    expect(await screen.findByText('Only that file counts.')).toBeTruthy()
  })

  it('drops only a role that phlo did not bring', () => {
    state.pick = 'role:analyst'
    open()
    expect(screen.queryByRole('button', { name: 'Drop the role' })).toBeNull()
    cleanup()
    state.pick = 'role:finance'
    open()
    expect(screen.getByRole('button', { name: 'Drop the role' })).toBeTruthy()
  })

  it('shows the token of a program once', async () => {
    vi.mocked(createServiceAccount).mockResolvedValueOnce({
      account: {
        subject: 'phlo-service:2',
        name: 'report',
        roles: ['viewer'],
        active: true,
        version: 1,
        created_at: '2026-10-05T00:00:00Z',
      },
      token: 'only-once',
    })
    open()
    await press('Let a program in')
    await write('What to call it', 'report')
    await press('Make its token')
    expect(await screen.findByText('only-once')).toBeTruthy()
    await press('I have it')
    expect(screen.queryByText('only-once')).toBeNull()
  })
})
