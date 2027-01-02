// @vitest-environment jsdom
/** Verifies that the page suggests, and that hiding or clearing a column is SQL that an admin sees. */
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { PersonalDataOf } from '@/components/access/personal-data'
import { changeAccess, getAdminIdentity } from '@/lib/data/api/admin'
import {
  getPersonalDataOf,
  lookForPersonalData,
} from '@/lib/data/api/personal-data'
import { forgetReads } from '@/lib/use-read'
import { Route } from './_app/personal-data'
import type * as React from 'react'
import type { AdminAccess } from '@/lib/data/api/admin'
import type { PersonalColumn, PersonalData } from '@/lib/data/api/personal-data'

const access: AdminAccess = {
  serviceAccounts: [],
  roleCatalog: {
    assignment_scope: 'installation',
    policy_status: 'available',
    changes: 'possible',
    programs: true,
    needs_reason: false,
    sign_in_page: true,
    subjects: [],
    items: ['admin', 'support'].map((name) => ({
      name,
      description: null,
      built_in: true,
      groups: [],
      includes: [],
      policies: [],
    })),
  },
}

const column = (
  name: string,
  more: Partial<PersonalColumn> = {},
): PersonalColumn => ({
  table: 'raw.customers',
  column: name,
  type: 'varchar',
  kind: 'email',
  called: 'email addresses',
  confidence: 'likely',
  why: 'Its name says so.',
  looked: true,
  nameable: true,
  ...more,
})

const found: PersonalData = {
  env: 'dev',
  columns: [
    column('email'),
    column('born', { called: 'dates of birth' }),
    column('city', { called: 'addresses', confidence: 'maybe' }),
  ],
  not_personal: [{ table: 'raw.shops', column: 'phone' }],
  known: [],
  hidden_from: null,
  not_followed: [],
  tables: 7,
  tables_read: 0,
  unread: [],
  look: {
    state: 'never',
    done: 0,
    total: 0,
    finished_at: null,
    message: null,
  },
  can_hide: true,
}

const state: {
  found: PersonalData | null
  access: AdminAccess | null
  now: string
  pick?: string
} = { found, access, now: '2026-10-10T00:00:00Z' }

vi.mock('@/lib/data/api/admin', async (original) => ({
  ...(await original<object>()),
  changeAccess: vi.fn(),
  getAdminIdentity: vi.fn(),
}))
vi.mock('@/lib/data/api/personal-data', () => ({
  getPersonalData: vi.fn(),
  getPersonalDataOf: vi.fn(),
  lookForPersonalData: vi.fn(),
}))
vi.mock('@/lib/use-pick', () => ({
  usePick: () => ({ open: vi.fn(), back: vi.fn() }),
}))
vi.mock('@tanstack/react-router', () => ({
  createFileRoute: () => (options: { component?: React.ComponentType }) => ({
    options,
    useLoaderData: () => state,
    useSearch: () => ({ env: 'dev', pick: state.pick }),
  }),
  Link: ({ children }: { children: React.ReactNode }) => (
    <a href="/">{children}</a>
  ),
  useRouter: () => ({ invalidate: () => Promise.resolve() }),
  useRouterState: () => 0,
}))

const page = () => {
  const Page = Route.options.component as React.ComponentType
  return render(<Page />)
}
const button = (name: string | RegExp) => screen.getByRole('button', { name })

afterEach(() => {
  cleanup()
  forgetReads()
  vi.clearAllMocks()
  Object.assign(state, { found, access, pick: undefined })
})

describe('Personal data', () => {
  it('hides what it is sure of from everyone but the roles chosen', async () => {
    vi.mocked(changeAccess).mockResolvedValue({
      did: ['Done.'],
      notes: [],
      files: [],
    })
    const { container } = page()
    expect((await axe(container)).violations).toEqual([])
    expect(screen.getByRole('checkbox', { name: 'city' }).ariaChecked).toBe(
      'false',
    )
    await userEvent.click(button('Hide 2 columns'))
    const dialog = within(screen.getByRole('dialog'))
    await userEvent.click(dialog.getByRole('checkbox', { name: 'Support' }))
    await userEvent.click(dialog.getByRole('button', { name: 'Hide them' }))
    expect(changeAccess).toHaveBeenCalledWith({
      data: {
        sql:
          'ALTER TABLE raw.customers ALTER COLUMN email SET LABEL personal;\n' +
          'ALTER TABLE raw.customers ALTER COLUMN born SET LABEL personal;\n' +
          'ALTER LABEL personal HIDE EXCEPT ROLE admin, support;',
        reason: '',
      },
    })
  })

  it('only labels a column once a rule hides personal data', async () => {
    state.found = { ...found, hidden_from: 'everyone except role admin' }
    page()
    await userEvent.click(screen.getByRole('checkbox', { name: 'born' }))
    await userEvent.click(button('Hide 1 column'))
    const dialog = within(screen.getByRole('dialog'))
    expect(
      dialog.getByText(/It is hidden from everyone except role admin/),
    ).toBeTruthy()
    expect(dialog.queryByRole('checkbox')).toBeNull()
    expect(
      dialog.getByText(
        'ALTER TABLE raw.customers ALTER COLUMN email SET LABEL personal;',
      ),
    ).toBeTruthy()
  })

  it('says what personal data is made from, and hides it all at once', async () => {
    state.found = {
      ...found,
      known: [
        {
          table: 'gold.contacts',
          column: 'contact',
          personal: true,
          made_from: 'raw.customers.email',
          hidden: false,
        },
      ],
      not_followed: [
        {
          table: 'gold.mails',
          why: 'it is written in Python',
          reads: ['raw.customers.email'],
        },
      ],
    }
    state.pick = 'gold.contacts'
    const { container } = page()
    expect((await axe(container)).violations).toEqual([])
    expect(
      screen.getByText(/made from raw.customers.email, hidden from nobody/),
    ).toBeTruthy()
    expect(
      screen.getByText(
        /reads raw.customers.email, and it is written in Python/,
      ),
    ).toBeTruthy()
    await userEvent.click(button('Say that contact is not personal'))
    expect(
      screen.getByText(
        'ALTER TABLE gold.contacts ALTER COLUMN contact DROP LABEL personal;',
      ),
    ).toBeTruthy()
    await userEvent.click(button('Cancel'))
    await userEvent.click(button('Hide personal data'))
    expect(
      screen.getByText('ALTER LABEL personal HIDE EXCEPT ROLE admin;'),
    ).toBeTruthy()
  })

  it('stops suggesting a column, and can be told to start again', async () => {
    page()
    await userEvent.click(screen.getByRole('checkbox', { name: 'born' }))
    await userEvent.click(button('Not personal data'))
    expect(
      screen.getByText(
        'ALTER TABLE raw.customers ALTER COLUMN email SET NOT PERSONAL DATA;',
      ),
    ).toBeTruthy()
    cleanup()
    state.pick = 'raw.shops'
    page()
    await userEvent.click(button('Suggest phone again'))
    expect(
      screen.getByText(
        'ALTER TABLE raw.shops ALTER COLUMN phone DROP NOT PERSONAL DATA;',
      ),
    ).toBeTruthy()
  })

  it('says that it only went by names, and looks at values when asked', async () => {
    page()
    expect(screen.getByRole('status').textContent).toMatch(/went by the names/)
    await userEvent.click(button('Look at every table'))
    expect(lookForPersonalData).toHaveBeenCalledWith({ data: { env: 'dev' } })
  })

  it('counts the tables while it looks, and names those it could not read', () => {
    state.found = {
      ...found,
      tables_read: 3,
      unread: ['raw.broken'],
      look: { ...found.look, state: 'running', done: 3, total: 7 },
    }
    page()
    expect(button('Looking, 3 of 7')).toHaveProperty('disabled', true)
    expect(screen.getByText('raw.broken')).toBeTruthy()
  })

  it('keeps a hidden column in the list, and can show it again', async () => {
    vi.mocked(changeAccess).mockResolvedValue({
      did: ['Done.'],
      notes: [],
      files: [],
    })
    state.found = {
      ...found,
      known: [
        {
          table: 'raw.orders',
          column: 'phone',
          personal: false,
          made_from: null,
          hidden: true,
        },
      ],
    }
    state.pick = 'raw.orders'
    page()
    expect(screen.getByText('phone is hidden')).toBeTruthy()
    await userEvent.click(button('Show phone again'))
    const dialog = within(screen.getByRole('dialog'))
    await userEvent.click(dialog.getByRole('button', { name: 'Show it' }))
    expect(changeAccess).toHaveBeenCalledWith({
      data: {
        sql: 'ALTER TABLE raw.orders ALTER COLUMN phone DROP MASK;',
        reason: '',
      },
    })
  })

  it('offers no hiding where the engine cannot, or to someone who may not', () => {
    state.found = { ...found, can_hide: false }
    page()
    expect(button('Hide 2 columns')).toHaveProperty('disabled', true)
    expect(button('Not personal data')).toHaveProperty('disabled', false)
    expect(screen.getByText(/cannot hide columns/)).toBeTruthy()
    cleanup()
    state.found = found
    state.access = {
      ...access,
      roleCatalog: { ...access.roleCatalog, changes: 'not_allowed' },
    }
    page()
    expect(button('Not personal data')).toHaveProperty('disabled', true)
    cleanup()
    state.found = null
    page()
    expect(screen.getByText(/Only admins see/)).toBeTruthy()
  })
})

describe('Personal data on the page of a table', () => {
  it('suggests to admins, and says nothing to others', async () => {
    vi.mocked(getAdminIdentity).mockResolvedValue(access)
    vi.mocked(getPersonalDataOf).mockResolvedValue(found)
    render(<PersonalDataOf env="dev" table="raw.customers" />)
    expect(
      await screen.findByText('This looks like personal data'),
    ).toBeTruthy()
    cleanup()
    forgetReads()
    vi.mocked(getPersonalDataOf).mockResolvedValue(null)
    const { container } = render(
      <PersonalDataOf env="dev" table="raw.customers" />,
    )
    await waitFor(() => expect(getPersonalDataOf).toHaveBeenCalledTimes(2))
    expect(container.textContent).toBe('')
  })
})
