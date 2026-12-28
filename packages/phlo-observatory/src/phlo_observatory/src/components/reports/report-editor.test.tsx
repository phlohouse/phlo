// @vitest-environment jsdom
/** Checks writing a report: its preview, the name of its file and saving it. */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { ReportEditor } from './report-editor'
import type * as React from 'react'

const fakes = vi.hoisted(() => ({
  draw: vi.fn(),
  blocker: { shouldBlockFn: () => false },
}))
vi.mock('@/lib/data/api/reports', async (original) => ({
  ...(await original()),
  drawReport: fakes.draw,
}))
vi.mock('@/components/phlo/page', () => ({
  PageHeader: (props: { title: string; actions: React.ReactNode }) => (
    <header>
      <h1>{props.title}</h1>
      {props.actions}
    </header>
  ),
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true, reason: null }),
}))
vi.mock('@/components/query/sql-editor', () => ({
  SqlEditor: (props: {
    label: string
    value: string
    onChange: (value: string) => void
  }) => (
    <textarea
      aria-label={props.label}
      value={props.value}
      onChange={(event) => props.onChange(event.target.value)}
    />
  ),
}))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useBlocker: (options: typeof fakes.blocker) => {
    fakes.blocker = options
  },
}))

const text = '```report\ntitle: Sales\n```\n'
const onSave = vi.fn()
beforeEach(() => {
  vi.resetAllMocks()
  onSave.mockResolvedValue(null)
  fakes.draw.mockResolvedValue({
    state: 'ok',
    data: { html: '<p>1</p>', warnings: [], parameters: { days: 7 } },
  })
})
afterEach(cleanup)

const show = (name: string | null, taken: Array<string> = [], asItIs = false) =>
  render(
    <ReportEditor
      env="prod"
      start={text}
      onClose={() => {}}
      {...{ name, taken, asItIs, onSave }}
    />,
  )
const type = (value: string) =>
  fireEvent.change(screen.getByLabelText('Text of the report'), {
    target: { value },
  })
const save = () =>
  screen.getByRole<HTMLButtonElement>('button', { name: 'Save' })

it('names a new file after its title, and one that is there under the next number', async () => {
  show(null, ['sales'])
  expect(screen.getByLabelText('The name of its file')).toHaveProperty(
    'value',
    'sales_2',
  )
  await userEvent.click(save())
  expect(onSave).toHaveBeenCalledWith('sales_2', text)
})

it('does not save under a name that is taken', () => {
  show(null, ['sales'])
  fireEvent.change(screen.getByLabelText('The name of its file'), {
    target: { value: 'sales' },
  })
  expect(screen.getByText(/There is a report with that name/)).toBeTruthy()
  expect(save().disabled).toBe(true)
  fireEvent.keyDown(window, { key: 's', ctrlKey: true })
  expect(onSave).not.toHaveBeenCalled()
})

it('saves with the keyboard, and only asks before leaving what is not saved', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(false)
  show('sales')
  expect(save().disabled).toBe(true)
  expect(fakes.blocker.shouldBlockFn()).toBe(false)
  type(`${text}More`)
  expect(fakes.blocker.shouldBlockFn()).toBe(true)
  onSave.mockResolvedValueOnce('Somebody else changed it.')
  fireEvent.keyDown(window, { key: 's', metaKey: true })
  await screen.findByText('Somebody else changed it.')
  expect(fakes.blocker.shouldBlockFn()).toBe(true)
  await userEvent.click(save())
  expect(onSave).toHaveBeenLastCalledWith('sales', `${text}More`)
  await waitFor(() => expect(fakes.blocker.shouldBlockFn()).toBe(false))
})

it('saves a file that was changed outside Observatory as it is', async () => {
  show('sales', [], true)
  await userEvent.click(save())
  expect(onSave).toHaveBeenCalledWith('sales', text)
})

it('draws it at once, and again with other values', async () => {
  show('sales')
  expect(await screen.findByTitle('Preview of Sales')).toHaveProperty(
    'srcdoc',
    '<p>1</p>',
  )
  await userEvent.clear(screen.getByLabelText('days'))
  await userEvent.type(screen.getByLabelText('days'), '30')
  expect(screen.getByText(/You changed something/)).toBeTruthy()
  await userEvent.type(screen.getByLabelText('days'), '{Enter}')
  await waitFor(() =>
    expect(fakes.draw).toHaveBeenLastCalledWith({
      data: { env: 'prod', text, values: { days: 30 } },
    }),
  )
})

it('keeps the last page beside a mistake', async () => {
  show('sales')
  await screen.findByTitle('Preview of Sales')
  fakes.draw.mockResolvedValue({ state: 'refused', message: 'No such query' })
  await userEvent.click(screen.getAllByRole('button', { name: 'Preview' })[1])
  await screen.findByText('No such query')
  expect(screen.getByTitle('Preview of Sales')).toBeTruthy()
})

it('draws in a frame that reaches neither Observatory nor who is signed in', async () => {
  show('sales')
  const frame = await screen.findByTitle('Preview of Sales')
  expect(frame.getAttribute('sandbox')).not.toContain('allow-same-origin')
})
