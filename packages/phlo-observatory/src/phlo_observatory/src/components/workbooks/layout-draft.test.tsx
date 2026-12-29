// @vitest-environment jsdom
/** Checks the page around the sheet: what phlo reads beside it, and the buttons for its frame. */
import { act, cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { LayoutDraft } from './layout-draft'
import type { WorkbookLook } from '@/lib/data/api/workbooks'

const { lookAtWorkbook } = vi.hoisted(() => ({ lookAtWorkbook: vi.fn() }))
vi.mock('@/lib/data/api/workbooks', () => ({ lookAtWorkbook }))
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  useBlocker: () => {},
}))
afterEach(cleanup)

const looked: WorkbookLook = {
  filename: 'visit.xlsx',
  layout: 'visit',
  version: 'v1',
  reason: null,
  problems: [],
  sheets: [],
  tables: [
    {
      table: 'visit',
      columns: [
        { name: 'stencil_version', type: 'str', mark: null, part: null },
        { name: 'site', type: 'str', mark: 'Site', part: null },
      ],
      rows: [['v1', 'Leeds']],
      row_count: 1,
    },
    {
      table: 'visit_samples',
      columns: [{ name: 'tube', type: 'str', mark: 'Samples', part: 'Tube' }],
      rows: [['EDTA'], ['EDTA']],
      row_count: 2,
    },
  ],
}

/** Draws the page, and stands in for the editor in its frame. */
function draw(look: WorkbookLook = looked) {
  lookAtWorkbook.mockResolvedValue({ state: 'ok', data: look })
  render(
    <LayoutDraft
      env="dev"
      name="visit"
      workbook={new File(['x'], 'visit.xlsx')}
      saved={{ current: false }}
      header={{ title: 'visit.xlsx' }}
      above={<p>What to call it</p>}
      actions={({ fits, tables }) => (
        <button disabled={!fits}>Make {tables} tables</button>
      )}
    />,
  )
  const frame = screen.getByTitle<HTMLIFrameElement>(/visit\.xlsx, to mark/)
  const page = frame.contentWindow!
  const asked = vi.spyOn(page, 'postMessage').mockImplementation(() => {})
  const says = (data: unknown) =>
    act(() => {
      window.dispatchEvent(
        new MessageEvent('message', {
          data,
          origin: window.location.origin,
          source: page,
        }),
      )
    })
  const state = { canUndo: false, advanced: false, left: 0, selected: null }
  says({ type: 'stencil:change', schema: 'name: visit' })
  says({ type: 'stencil:state', ...state })
  return {
    asked,
    says,
    is: (change: object) =>
      says({ type: 'stencil:state', ...state, ...change }),
  }
}

it('shows what each table gets, lights what is open and goes to what someone picks', async () => {
  const { asked, is } = draw()
  const tube = await screen.findByRole('button', { name: 'tube' })
  expect(screen.getByText('Make 2 tables')).toHaveProperty('disabled', false)
  expect(screen.queryByText('stencil_version')).toBeNull()

  await userEvent.click(tube)
  await userEvent.click(screen.getByRole('button', { name: 'site' }))
  expect(asked.mock.calls.map(([message]) => message)).toEqual([
    { type: 'stencil:show', name: 'Samples', column: 'Tube' },
    { type: 'stencil:show', name: 'Site', column: undefined },
  ])

  is({ selected: { name: 'Samples', column: 'Tube' } })
  expect(tube.getAttribute('aria-pressed')).toBe('true')
  is({ selected: { name: 'Site', column: null } })
  expect(tube.getAttribute('aria-pressed')).toBe('false')
  expect(
    screen.getByRole('button', { name: 'site' }).getAttribute('aria-pressed'),
  ).toBe('true')
})

it('undoes on the sheet, and gives the room of the panel to Advanced', async () => {
  const { asked, is } = draw()
  await screen.findByRole('button', { name: 'tube' })
  const undo = screen.getByRole('button', { name: 'Undo' })
  expect(undo).toHaveProperty('disabled', true)

  is({ canUndo: true })
  await userEvent.click(undo)
  await userEvent.click(screen.getByRole('button', { name: 'Advanced' }))
  expect(asked.mock.calls.map(([message]) => message)).toEqual([
    { type: 'stencil:undo' },
    { type: 'stencil:advanced', open: true },
  ])

  is({ advanced: true })
  expect(screen.queryByRole('button', { name: 'tube' })).toBeNull()
  // What the page asks and what went wrong stay in sight without the panel.
  expect(screen.getAllByText('What to call it')).toHaveLength(1)

  is({})
  await userEvent.click(screen.getByRole('button', { name: 'What phlo reads' }))
  expect(screen.queryByRole('button', { name: 'tube' })).toBeNull()
  expect(screen.getAllByText('What to call it')).toHaveLength(1)
})

it('goes to the mark that a problem is about', async () => {
  const { asked } = draw({
    ...looked,
    tables: [],
    problems: [{ field: 'site', ref: 'B2', message: 'It is empty' }],
  })
  await userEvent.click(await screen.findByRole('button', { name: /empty/ }))
  await waitFor(() =>
    expect(asked).toHaveBeenCalledWith(
      { type: 'stencil:show', name: 'site', column: undefined },
      window.location.origin,
    ),
  )
  expect(screen.getByText('Make 0 tables')).toHaveProperty('disabled', true)
})

it('reads the workbook that someone opened on the sheet for a new kind', async () => {
  const { says } = draw()
  await screen.findByRole('button', { name: 'tube' })
  says({
    type: 'stencil:workbook',
    filename: 'Rev5.xlsx',
    workbook: new ArrayBuffer(8),
  })
  expect(screen.getByText(/The sheet shows Rev5.xlsx/)).toBeTruthy()
  await waitFor(() => {
    const { data } = lookAtWorkbook.mock.lastCall![0] as { data: FormData }
    expect((data.get('file') as File).name).toBe('Rev5.xlsx')
  })
})

it('says when the sheet shows another kind than the workbook that phlo reads', async () => {
  const { says } = draw()
  await screen.findByRole('button', { name: 'tube' })
  says({ type: 'stencil:change', schema: 'name: visit', version: 'v1' })
  expect(screen.queryByText(/The sheet shows the kind/)).toBeNull()

  says({ type: 'stencil:change', schema: 'name: visit', version: 'v2' })
  expect(screen.getByText(/The sheet shows the kind/).textContent).toBe(
    'The sheet shows the kind “v2”. What follows is from visit.xlsx, which is the kind “v1”.',
  )
})
