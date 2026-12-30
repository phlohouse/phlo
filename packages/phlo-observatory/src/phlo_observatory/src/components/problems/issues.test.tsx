// @vitest-environment jsdom
/** Making an issue about a problem, and asking for something new. */
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { problemDetail } from '@/lib/problem.fixture'
import { forgetReads } from '@/lib/use-read'
import { ReportDialog } from './dialogs'
import { CreateIssue } from './issues'
import { AskedFor } from './reports-about'
import type { Asked } from './dialogs'

const api = vi.hoisted(() => ({
  askForMore: vi.fn(),
  createIssue: vi.fn(),
  getIssueDraft: vi.fn(),
  getPlaces: vi.fn(),
  getTrackers: vi.fn(),
}))
const permission = vi.hoisted(() => ({ allowed: true }))
vi.mock('@/lib/data/api/issues', () => api)
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => permission,
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouter: () => ({
    invalidate: () => Promise.resolve(),
    buildLocation: () => ({ href: '/?pick=problem:p-1' }),
  }),
  useRouterState: () => 1,
}))

const github = {
  name: 'github',
  title: 'GitHub Issues',
  readers: 'Anyone who can read the repository can read it.',
  needs: null,
  missing_secrets: [],
}
const jira = { ...github, name: 'jira', title: 'Jira' }
const issue = {
  tracker: 'GitHub Issues',
  label: '#482',
  url: 'https://github.com/acme/shop-data/issues/482',
}

beforeEach(() => {
  vi.resetAllMocks()
  forgetReads()
  permission.allowed = true
  api.getTrackers.mockResolvedValue({ items: [github] })
  api.getPlaces.mockResolvedValue({
    items: [
      { id: 'acme/shop-data', label: 'acme/shop-data' },
      { id: 'acme/website', label: 'acme/website' },
    ],
  })
  api.getIssueDraft.mockResolvedValue({
    title: 'Refunds look doubled',
    text: 'Since Monday.',
    holds: 'It holds what was reported.',
  })
  api.createIssue.mockResolvedValue(problemDetail({ issue }))
  api.askForMore.mockResolvedValue(issue)
})
afterEach(cleanup)

const open = async () => {
  render(<CreateIssue env="prod" problem={problemDetail()} />)
  await userEvent.click(
    await screen.findByRole('button', { name: 'Create issue' }),
  )
  return within(await screen.findByRole('dialog'))
}

describe('an issue about a problem', () => {
  it('is read and changed before it is made, and sent again after an error', async () => {
    const dialog = await open()
    const [title, text] = await dialog.findAllByRole('textbox')
    expect((title as HTMLInputElement).value).toBe('Refunds look doubled')
    expect((text as HTMLTextAreaElement).value).toBe('Since Monday.')
    expect(
      dialog.getByText(/It holds what was reported. Anyone who can read/),
    ).toBeTruthy()
    expect((await axe(screen.getByRole('dialog'))).violations).toHaveLength(0)
    await userEvent.type(text, ' Look.')
    api.createIssue.mockRejectedValueOnce(new Error('GitHub can’t be reached.'))
    const send = dialog.getByRole('button', { name: 'Create issue' })
    await userEvent.click(send)
    expect(await dialog.findByText('GitHub can’t be reached.')).toBeTruthy()
    await userEvent.click(send)
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    const [first, second] = api.createIssue.mock.calls.map(([{ data }]) => data)
    expect(second).toMatchObject({
      id: 'p-1',
      key: first.key,
      tracker: 'github',
      place: 'acme/shop-data',
      text: 'Since Monday. Look.',
    })
  })

  it('says what a tracker still needs, and offers the other one', async () => {
    const needs = {
      ...jira,
      needs: 'phlo needs a token from Jira.',
      missing_secrets: ['JIRA_API_TOKEN'],
    }
    api.getTrackers.mockResolvedValue({ items: [needs, github] })
    const dialog = await open()
    // The one that works is picked first.
    expect(await dialog.findByText('acme/shop-data')).toBeTruthy()
    await userEvent.click(dialog.getByRole('combobox', { name: 'Tracker' }))
    await userEvent.click(await screen.findByRole('option', { name: 'Jira' }))
    expect(dialog.getByText(/phlo needs a token from Jira/)).toBeTruthy()
    expect(dialog.getByText(/phlo secrets set JIRA_API_TOKEN/)).toBeTruthy()
    expect(
      dialog.getByRole<HTMLButtonElement>('button', { name: 'Create issue' })
        .disabled,
    ).toBe(true)
  })

  it.each([
    ['no package brings a tracker', {}, []],
    ['it has one', { issue }, [github]],
    ['it is over', { ended_at: '2026-12-22T09:00:00Z' }, [github]],
  ])('is not offered when %s', async (_, more, items) => {
    api.getTrackers.mockResolvedValue({ items })
    render(<CreateIssue env="prod" problem={problemDetail(more)} />)
    await Promise.resolve()
    expect(screen.queryByRole('button')).toBeNull()
  })
})

describe('asking for something new', () => {
  const show = (onAsked?: (asked: Asked) => void) =>
    render(
      <ReportDialog
        env="prod"
        table="gold.daily_sales"
        owner={null}
        open
        onAsked={onAsked}
        onClose={vi.fn()}
      />,
    )

  it('becomes an issue that names the table', async () => {
    const onAsked = vi.fn()
    show(onAsked)
    await userEvent.click(
      await screen.findByRole('radio', { name: /I need something new/ }),
    )
    const [what] = screen.getAllByRole('textbox')
    await userEvent.type(what, 'Refunds by reason')
    const send = screen.getByRole('button', { name: 'Create issue' })
    await waitFor(() =>
      expect((send as HTMLButtonElement).disabled).toBe(false),
    )
    await userEvent.click(send)
    await waitFor(() =>
      expect(onAsked).toHaveBeenCalledWith({
        table: 'gold.daily_sales',
        title: 'Refunds by reason',
        issue,
      }),
    )
    expect(api.askForMore.mock.lastCall?.[0].data).toMatchObject({
      asset_id: 'gold.daily_sales',
      place: 'acme/shop-data',
      title: 'Refunds by reason',
    })
  })

  it('is not offered without a tracker that works', async () => {
    api.getTrackers.mockResolvedValue({
      items: [{ ...github, needs: 'phlo needs a token.' }],
    })
    show(vi.fn())
    await waitFor(() => expect(api.getTrackers).toHaveBeenCalled())
    expect(screen.queryByRole('radio')).toBeNull()
    expect(screen.getByText(/Everyone who opens the table/)).toBeTruthy()
  })

  it('is followed from the table, and from no other', () => {
    const asked = { table: 'daily_sales', title: 'Refunds by reason', issue }
    const { rerender } = render(<AskedFor asked={asked} table="daily_sales" />)
    expect(
      screen.getByRole('link', { name: '#482' }).getAttribute('href'),
    ).toBe(issue.url)
    rerender(<AskedFor asked={asked} table="orders" />)
    expect(screen.queryByRole('link')).toBeNull()
  })
})
