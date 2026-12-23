// @vitest-environment jsdom
/** Verifies that the page says who can get in, and that a change to it is signed with a reason. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { changeMemberRoles, createInvitation } from '@/lib/data/api/admin'
import { Route } from './_app/people'
import type * as React from 'react'
import type { AdminAccess, AdminMember } from '@/lib/data/api/admin'

const state: { access: AdminAccess; now: string; pick?: string } = {
  now: '2026-10-10T00:00:00Z',
  access: {
    members: [],
    invitations: [],
    serviceAccounts: [],
    roleCatalog: {
      assignment_scope: 'installation',
      policy_status: 'available',
      changes: 'possible',
      subjects: [],
      items: ['admin', 'analyst', 'operator', 'service', 'viewer'].map(
        (name) => ({
          name,
          description: null,
          assignable: true,
          groups: [],
          includes: [],
          policies:
            name === 'analyst'
              ? [
                  {
                    policy_id: 'ask',
                    effect: 'allow',
                    action: 'dataset.query',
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
  changeMemberRoles: vi.fn(),
  createInvitation: vi.fn(),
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
}))

const grace: AdminMember = {
  subject: 'grace-id',
  email: 'grace@example.com',
  principal_type: 'user',
  roles: ['analyst', 'viewer'],
  active: true,
  version: 7,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-02T00:00:00Z',
}

afterEach(() => {
  cleanup()
  Object.assign(state.access, {
    members: [],
    invitations: [],
    serviceAccounts: [],
  })
  Object.assign(state.access.roleCatalog, { changes: 'possible', subjects: [] })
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

describe('people and access', () => {
  it('lists everyone who can get in, with who is still to come', async () => {
    state.access.members = [grace]
    state.access.invitations = [
      {
        invitation_id: 'one',
        email: 'ada@example.com',
        roles: ['admin'],
        status: 'pending',
        invited_by: 'grace-id',
        expires_at: '2026-10-12T00:00:00Z',
        created_at: '2026-10-05T00:00:00Z',
      },
    ]
    state.access.serviceAccounts = [
      {
        subject: 'service:loader',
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
    expect(names('Invited')).toEqual(['ada@example.com'])
    expect(names('Programs')).toEqual(['loader'])
    expect(names('Roles')).toHaveLength(5)
    expect(await axe(document.body)).toHaveProperty('violations', [])
  })

  it('says why nobody can get a role while nobody signs in', async () => {
    Object.assign(state.access.roleCatalog, {
      changes: 'no_sign_in',
      subjects: [{ subject: 'dev_user', kind: 'user', roles: ['admin'] }],
    })
    open()
    expect(screen.getByText(/Nobody has to sign in here/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Everyone' })).toBeTruthy()
    expect(
      screen.getByRole('button', { name: 'Invite someone' }),
    ).toHaveProperty('disabled', true)
    expect(screen.queryByRole('button', { name: 'Change the role' })).toBeNull()
    expect(await axe(document.body)).toHaveProperty('violations', [])
  })

  it('sends the whole set of roles with a reason, and keeps it after an error', async () => {
    const user = userEvent.setup()
    state.access.members = [grace]
    vi.mocked(changeMemberRoles).mockRejectedValueOnce(
      new Error('Someone changed this in the meantime.'),
    )
    open()
    await user.click(screen.getByRole('button', { name: 'Change the role' }))
    const change = () => screen.getByRole('button', { name: 'Change it' })
    await user.type(screen.getByRole('textbox', { name: 'Why' }), 'Night runs')
    expect(change()).toHaveProperty('disabled', true)
    await user.click(screen.getByRole('checkbox', { name: /^Operator/ }))
    await user.click(change())
    expect((await screen.findByRole('alert')).textContent).toBe(
      'Someone changed this in the meantime.',
    )
    expect(changeMemberRoles).toHaveBeenCalledWith({
      data: expect.objectContaining({
        subject: 'grace-id',
        roles: ['analyst', 'viewer', 'operator'],
        expectedVersion: 7,
        justification: 'Night runs',
        confirmed: true,
      }),
    })
    expect(change()).toHaveProperty('disabled', false)
  })

  it('shows the link of an invitation once', async () => {
    const user = userEvent.setup()
    vi.mocked(createInvitation).mockResolvedValueOnce({
      invitation_id: 'two',
      email: 'ada@example.com',
      roles: ['viewer'],
      status: 'pending',
      invited_by: 'grace-id',
      expires_at: '2026-10-12T00:00:00Z',
      created_at: '2026-10-05T00:00:00Z',
      token: 'only-once',
    })
    open()
    await user.click(screen.getByRole('button', { name: 'Invite someone' }))
    expect(screen.queryByRole('checkbox', { name: /^Service/ })).toBeNull()
    await user.type(
      screen.getByRole('textbox', { name: 'Their email address' }),
      'ada@example.com',
    )
    await user.type(screen.getByRole('textbox', { name: 'Why' }), 'Joins')
    await user.click(screen.getByRole('button', { name: 'Invite them' }))
    expect(
      await screen.findByText(/\/join\?invitation=only-once$/),
    ).toBeTruthy()
    await user.click(screen.getByRole('button', { name: 'I have it' }))
    expect(screen.queryByText(/only-once/)).toBeNull()
  })
})
