// @vitest-environment jsdom
/** Checks whom an author shares a report with, and that nobody gets more than was asked. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { startSettings } from '@/lib/reports'
import { report } from '@/lib/report.fixture'
import { ShareDialog, asLists, sharedWith } from './share-dialog'
import type { ReportSettings } from '@/lib/data/api/reports'

const fakes = vi.hoisted(() => ({ choices: vi.fn() }))
vi.mock('@/lib/data/api/reports', async (original) => ({
  ...(await original()),
  getReportChoices: fakes.choices,
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useRouterState: () => undefined,
}))
vi.mock('@/lib/time', async (original) => ({
  ...(await original()),
  useTimeZone: () => 'UTC',
}))

const onSave = vi.fn()
const onClose = vi.fn()
beforeEach(() => {
  vi.resetAllMocks()
  onSave.mockResolvedValue(null)
  fakes.choices.mockResolvedValue({
    users: ['sam@shop.test'],
    roles: ['sales'],
    destinations: ['partner'],
  })
})
afterEach(cleanup)

const show = (settings: ReportSettings = startSettings) =>
  render(
    <ShareDialog
      env="prod"
      report={report()}
      {...{ settings, onSave, onClose }}
    />,
  )
const press = (name: string) =>
  userEvent.click(screen.getByRole('button', { name }))
const saved = (): ReportSettings => onSave.mock.lastCall?.[0]

it('starts with nobody, and gives a new person no more than reading', async () => {
  show()
  await screen.findByText('Send each build to partner')
  expect(await axe(document.body)).toHaveProperty('violations', [])
  expect(screen.queryByRole('list', { name: 'People and roles' })).toBeNull()
  await userEvent.type(
    screen.getByLabelText('Name or email address'),
    ' sam@shop.test {Enter}',
  )
  await press('Save')
  expect(saved()).toEqual({
    ...startSettings,
    readers: { users: ['sam@shop.test'], roles: [], everyone: false },
  })
  expect(onClose).toHaveBeenCalledOnce()
})

it('counts a name that was typed and not added', async () => {
  show()
  await userEvent.type(screen.getByLabelText('Name or email address'), 'sam')
  await press('Save')
  expect(saved().readers.users).toEqual(['sam'])
})

it('takes someone off', async () => {
  show({
    ...startSettings,
    editors: { users: ['ada', 'sam'], roles: [], everyone: false },
  })
  await press('Remove sam')
  await press('Save')
  expect(saved().editors.users).toEqual(['ada'])
})

it('keeps a place that is not in phlo.yaml any more until someone takes it off', async () => {
  show({ ...startSettings, deliver_to: ['old'] })
  await screen.findByText('Send each build to partner')
  await userEvent.click(screen.getByText('Send each build to partner'))
  await userEvent.click(screen.getByText('Send each build to old'))
  await userEvent.click(screen.getByText('Make a PDF of each build too'))
  await press('Save')
  expect(saved()).toEqual({
    ...startSettings,
    deliver_to: ['partner'],
    pdf: true,
  })
})

it('stays open with what is wrong', async () => {
  onSave.mockResolvedValue('Somebody else changed it.')
  show()
  await press('Save')
  await waitFor(() =>
    expect(screen.getByText('Somebody else changed it.')).toBeTruthy(),
  )
  expect(onClose).not.toHaveBeenCalled()
})

it('keeps both lists as they were, with each name once', () => {
  const settings = {
    readers: { users: ['ada', 'sam'], roles: ['sales'], everyone: true },
    editors: { users: ['ada'], roles: [], everyone: false },
  }
  expect(asLists(sharedWith(settings), true)).toEqual({
    readers: { users: ['sam'], roles: ['sales'], everyone: true },
    editors: { users: ['ada'], roles: [], everyone: false },
  })
})
