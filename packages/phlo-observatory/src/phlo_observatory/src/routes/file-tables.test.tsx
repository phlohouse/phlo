// @vitest-environment jsdom
/** Checks the pages that turn a file into a table: what they ask, save and offer. */
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { brokenFileTable, fileTable } from '@/lib/file-table.fixture'
import { WithInstalled } from '@/lib/installed-pages.fixture'
import { ReadFile } from '@/components/file-tables/read-file'
import { Start } from '@/components/file-tables/start'
import { choose } from '@/test/choose'
import { Route as Ask } from './_app/file-tables/$table.ask'
import { Route as Checks } from './_app/file-tables/$table.checks'
import { Route as Fix } from './_app/file-tables/$table.fix'
import { Route as First } from './_app/file-tables/$table.index'
import { Route as Keep } from './_app/file-tables/$table.keep'
import type * as React from 'react'
import type { CsvUpload } from '@/lib/data/api/uploads'
import type { FileTable } from '@/lib/data/api/file-tables'

const state = vi.hoisted(
  (): { navigate: ReturnType<typeof vi.fn>; data: unknown } => ({
    navigate: vi.fn(),
    data: {},
  }),
)
const api = vi.hoisted(() => ({
  createFileTable: vi.fn(),
  loadFileTable: vi.fn(),
  saveFileTableChecks: vi.fn(),
  saveFileTableSchedule: vi.fn(),
  setRowsAside: vi.fn(),
  addTableFile: vi.fn(),
  practiseFixing: vi.fn(),
  keepSampleOrders: vi.fn(),
  takeTableBack: vi.fn(),
}))
const queries = vi.hoisted(() => ({
  submitQuery: vi.fn(),
  getQuerySession: vi.fn(),
  cancelQuery: vi.fn(),
  saveQuery: vi.fn(),
}))

vi.mock('@/lib/data/api/file-tables', () => ({
  ...api,
  getFileTable: vi.fn(),
  getFirstRows: vi.fn(),
}))
vi.mock('@/lib/data/api/query', () => queries)
vi.mock('@tanstack/react-router', async (original) => ({
  ...(await original()),
  createFileRoute: () => (options: object) => ({
    options,
    useLoaderData: () => state.data,
    useRouteContext: () => ({ projectZone: 'Asia/Tokyo' }),
  }),
  getRouteApi: () => ({
    useLoaderData: () => ({ me: { subject: 'sam' } }),
  }),
  useNavigate: () => state.navigate,
  useRouter: () => ({ invalidate: vi.fn() }),
  Link: ({ to, children }: { to: string; children: React.ReactNode }) => (
    <a href={to}>{children}</a>
  ),
}))

const upload = {
  upload_id: 'a'.repeat(32),
  env: 'prod',
  filename: 'orders.csv',
  row_count: 200,
  parse_errors: [],
  columns: [
    { column: 'Order ID', name: 'order_id', type: 'integer' },
    { column: 'day', name: 'day', type: 'date' },
    { column: 'coupon', name: 'coupon', type: 'string' },
  ].map((column) => ({ ...column, nullable: false, date_format: 'day_first' })),
  raw_columns: ['Order ID', 'day', 'coupon'],
  raw_rows: [{ 'Order ID': '1', day: '03/12/2026', coupon: '' }],
  questions: [
    {
      kind: 'date_order',
      column: 'day',
      example: '03/12/2026',
      day_first: '2026-12-03',
      month_first: '2026-03-12',
      likely: null,
    },
    {
      kind: 'empty_column',
      column: 'coupon',
      example: null,
      day_first: null,
      month_first: null,
      likely: null,
    },
  ],
} as unknown as CsvUpload

const about = {
  observed_at: '2026-12-23T07:05:00Z',
  table: { updated_at: '2026-12-23T07:04:00Z', state: 'up_to_date' },
  stopped_by: null,
  runs: [],
  next_at: null,
}
const page = (file: FileTable) => ({
  file,
  about,
  relation: 'raw.orders',
  rows: 200,
  dropped: null,
})

function open(route: { options: { component?: unknown } }, data: object) {
  state.data = { env: 'prod', ...data }
  const Page = route.options.component as React.ComponentType
  return render(
    <main>
      <Page />
    </main>,
    { wrapper: WithInstalled },
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  api.loadFileTable.mockResolvedValue({ state: 'started', run_id: 'r1' })
  api.saveFileTableChecks.mockImplementation(() => Promise.resolve(fileTable()))
  queries.submitQuery.mockResolvedValue({
    id: 'q1',
    status: 'completed',
    error: null,
    result: {
      columns: [],
      has_more: false,
      rows: [
        { country: 'US', total_amount: 90, orders: 9 },
        { country: 'GB', total_amount: 80, orders: 8 },
      ],
    },
  })
})
afterEach(cleanup)

/** What was sent in the last call. */
const sent = (call: ReturnType<typeof vi.fn>) =>
  (call.mock.lastCall as [{ data: any }] | undefined)?.[0].data
const button = (name: string | RegExp) => screen.getByRole('button', { name })
const disabled = (name: string | RegExp) =>
  (button(name) as HTMLButtonElement).disabled
const wentTo = () => state.navigate.mock.lastCall?.[0] as object

describe('Start', () => {
  it('offers three ways to begin', async () => {
    api.keepSampleOrders.mockResolvedValue({ upload_id: 'b'.repeat(32) })
    const { container } = render(<Start env="prod" />)
    expect(await axe(container)).toHaveProperty('violations', [])
    await userEvent.click(button('Load the sample'))
    expect(wentTo()).toMatchObject({
      to: '/file-tables/new',
      search: { upload: 'b'.repeat(32) },
    })
  })

  it('has no way to begin with a file where no package can take one', () => {
    render(<Start env="prod" files={false} />)
    expect(screen.queryByText('Upload a file')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Load the sample' })).toBeNull()
    expect(screen.getByRole('link', { name: 'See the sources' })).toBeTruthy()
  })

  it('says why it cannot take a file', () => {
    render(<Start env="prod" />)
    fireEvent.change(screen.getByLabelText('A CSV file from your computer'), {
      target: { files: [new File(['x'], 'orders.xlsx')] },
    })
    expect(screen.getByRole('alert').textContent).toContain('not a CSV file')
  })
})

describe('Reading a file', () => {
  it('loads once the dates are known, with what was answered', async () => {
    const { container } = render(<ReadFile env="prod" upload={upload} />)
    expect(await axe(container)).toHaveProperty('violations', [])
    expect(
      screen.getByText('phlo read 200 orders and has 2 questions'),
    ).toBeTruthy()
    expect(disabled('Load 200 orders')).toBe(true)
    await userEvent.click(button('No, 12 March'))
    expect(screen.getByText('12 Mar 2026')).toBeTruthy()
    await userEvent.click(button('Load 200 orders'))
    await waitFor(() => expect(state.navigate).toHaveBeenCalled())
    const data = sent(api.createFileTable)
    expect(data).toMatchObject({ table: 'orders', upload_id: upload.upload_id })
    expect(data.columns).toMatchObject([
      { source: 'Order ID', type: 'integer', dates: null, left_out: false },
      { source: 'day', type: 'date', dates: 'month_first', left_out: false },
      { source: 'coupon', type: 'string', left_out: true },
    ])
    expect(wentTo()).toMatchObject({ search: { run: 'r1' } })
  })

  it('does not take a name that a table cannot have', async () => {
    render(<ReadFile env="prod" upload={{ ...upload, questions: [] }} />)
    await userEvent.clear(screen.getByLabelText('Call the table'))
    await userEvent.type(screen.getByLabelText('Call the table'), 'My Orders')
    expect(disabled(/^Load 200/)).toBe(true)
    expect(screen.getByText(/Start with a letter/)).toBeTruthy()
  })

  it('shows what is wrong with a file it cannot read', () => {
    render(
      <ReadFile
        env="prod"
        upload={{ ...upload, parse_errors: ['Row 2 has 1 value.'] }}
      />,
    )
    expect(screen.getByRole('alert').textContent).toBe('Row 2 has 1 value.')
    expect(screen.queryByText('Load it')).toBeNull()
  })
})

describe('A table after its first load', () => {
  it('says it is ready and what to do next', async () => {
    const rows = Promise.resolve({
      error: null,
      value: {
        columns: [
          { name: 'source_row', type: 'varchar' },
          { name: 'ordered_at', type: 'date' },
        ],
        rows: [{ source_row: 'orders.csv:2', ordered_at: '2026-12-02' }],
      },
    })
    const { container } = open(First, {
      page: page(fileTable()),
      story: null,
      run: undefined,
      rows,
    })
    expect(screen.getByText('Your table orders is ready')).toBeTruthy()
    expect(await screen.findByText('2 Dec 2026')).toBeTruthy()
    expect(screen.queryByText('source_row')).toBeNull()
    expect(await screen.findByText('Orders for each country')).toBeTruthy()
    expect(await axe(container)).toHaveProperty('violations', [])
  })

  it('takes the table back only after asking', async () => {
    api.takeTableBack.mockResolvedValue({})
    open(First, { page: page(fileTable()), story: null, rows: null })
    await userEvent.click(button('Remove this table'))
    expect(api.takeTableBack).not.toHaveBeenCalled()
    await userEvent.click(button('Remove it'))
    expect(api.takeTableBack).toHaveBeenCalledOnce()
    expect(wentTo()).toMatchObject({ to: '/' })
  })

  it('says why the last load failed, and still shows the rows from before it', () => {
    open(First, {
      page: {
        ...page(fileTable()),
        about: {
          ...about,
          table: { ...about.table, state: 'stopped' },
          stopped_by: { run_id: 'r9', title: 'The disk is full' },
        },
      },
      story: null,
      run: undefined,
      rows: null,
    })
    expect(screen.getByText('The disk is full')).toBeTruthy()
    expect(
      screen.getByText(/still has the rows of the load before it/),
    ).toBeTruthy()
    expect(button('Load it again')).toBeTruthy()
    expect(screen.queryByText('Your table orders is ready')).toBeNull()
  })

  it('offers a dropped table back', () => {
    open(First, {
      page: {
        ...page(fileTable()),
        dropped: {
          table: 'raw.orders',
          drop_id: 'd1',
          dropped_at: '2026-12-24T09:00:00Z',
          dropped_by: null,
          kept_until: null,
          name_taken: false,
          may_restore: true,
        },
      },
      story: null,
      run: undefined,
      rows: null,
    })
    expect(screen.getByText(/This table was dropped/)).toBeTruthy()
    expect(button(/bring it back/i)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Load it' })).toBeNull()
  })

  it('leads to the row when a load failed', () => {
    open(First, {
      page: page(brokenFileTable()),
      run: 'r1',
      rows: null,
      story: {
        run: { state: 'failed', run_id: 'r1' },
        tables: [],
        reason: null,
      },
    })
    expect(screen.getByText('Orders didn’t load')).toBeTruthy()
    expect(
      screen.getByRole('link', { name: 'See the row and fix it' }),
    ).toBeTruthy()
  })
})

describe('Checks', () => {
  it('starts with the ones worth having and keeps what is turned on', async () => {
    const { container } = open(Checks, { file: fileTable() })
    expect(await axe(container)).toHaveProperty('violations', [])
    expect(button('Keep this check')).toBeTruthy()
    await userEvent.click(
      screen.getByRole('switch', { name: 'The amount is never above 500' }),
    )
    await userEvent.click(button('Keep these 2 checks'))
    expect(api.saveFileTableChecks).toHaveBeenLastCalledWith({
      data: {
        env: 'prod',
        table: 'orders',
        try_it: false,
        checks: [
          { column: 'country', rule: 'required', value: null },
          { column: 'amount', rule: 'maximum', value: 500 },
        ],
      },
    })
  })

  it('tells at once when a check someone wrote is broken already', async () => {
    api.saveFileTableChecks.mockResolvedValue(
      fileTable({
        problem_count: 1,
        bad_row_count: 1,
        problems: [
          {
            file: 'orders.csv',
            row: 4,
            column: 'amount',
            rule: 'maximum',
            message: 'amount is 281, above 250.',
            values: {},
          },
        ],
      }),
    )
    open(Checks, { file: fileTable() })
    await userEvent.click(button('Write your own'))
    await choose('Column', 'amount')
    await choose('What must be true', 'is never above')
    await userEvent.type(screen.getByLabelText('The number'), '250')
    await userEvent.click(button('Add it'))
    expect(await screen.findByText('1 row breaks it')).toBeTruthy()
    expect(screen.getByText(/next load would stop/)).toBeTruthy()
  })
})

it('answers a question and shows how', async () => {
  const { container } = open(Ask, page(fileTable()))
  expect(await screen.findByText('US, ahead of GB')).toBeTruthy()
  expect(await axe(container)).toHaveProperty('violations', [])
  await userEvent.click(button('Save this question'))
  expect(await screen.findByText(/Saved\./)).toBeTruthy()
  expect(sent(queries.saveQuery)).toMatchObject({
    name: 'Which country has the highest total amount?',
  })
})

describe('Keeping it up to date', () => {
  it('turns on the time that was chosen', async () => {
    const { container } = open(Keep, { page: page(fileTable()) })
    expect(await axe(container)).toHaveProperty('violations', [])
    // Tokyo is nine hours ahead of the reader.
    await choose('Look for new files', 'Every morning at 07:00')
    expect(
      screen.getByText('That is Asia/Tokyo time. Where you are it is 22:00.'),
    ).toBeTruthy()
    await choose('Look for new files', 'Every hour')
    await userEvent.click(button('Turn it on'))
    expect(api.saveFileTableSchedule).toHaveBeenCalledWith({
      data: { env: 'prod', table: 'orders', schedule: '0 * * * *' },
    })
  })

  it('takes a file from someone who brings it', async () => {
    open(Keep, { page: page(fileTable({ schedule: '0 7 * * *' })) })
    expect(button('Turn it off')).toBeTruthy()
    await userEvent.click(
      screen.getByRole('radio', { name: /I’ll bring them/ }),
    )
    fireEvent.change(screen.getByLabelText('A CSV file from your computer'), {
      target: { files: [new File(['a'], 'more.csv')] },
    })
    await waitFor(() => expect(state.navigate).toHaveBeenCalled())
    const data = sent(api.addTableFile)
    expect((data.get('file') as File).name).toBe('more.csv')
    expect(data.get('instead')).toBeNull()
  })
})

describe('Fixing a row', () => {
  it('shows it and offers three ways out', async () => {
    const { container } = open(Fix, {
      page: page(brokenFileTable()),
      depends: 2,
    })
    expect(await axe(container)).toHaveProperty('violations', [])
    expect(
      screen.getByText('New orders didn’t load: one has no country'),
    ).toBeTruthy()
    expect(screen.getByText('13 Dec 2026')).toBeTruthy()
    await userEvent.click(button('Load the other 22'))
    expect(sent(api.setRowsAside).rows).toEqual([{ file: 'next.csv', row: 15 }])
    await userEvent.click(button('Allow empty country'))
    expect(sent(api.saveFileTableChecks).checks).toEqual([])
    fireEvent.change(screen.getByLabelText('A CSV file from your computer'), {
      target: { files: [new File(['a'], 'corrected.csv')] },
    })
    await waitFor(() => expect(api.addTableFile).toHaveBeenCalled())
    // It takes the place of the file with the mistake, whatever it is called.
    expect(sent(api.addTableFile).get('instead')).toBe('next.csv')
  })

  it('offers only a corrected file when no check is in the way', () => {
    const file = brokenFileTable({
      bad_row_count: 0,
      problems: [
        {
          file: 'next.csv',
          row: null,
          column: 'country',
          rule: 'column',
          message: 'The file has no column called country.',
          values: {},
        },
      ],
    })
    open(Fix, { page: page(file), depends: 0 })
    expect(button('Add the corrected file')).toBeTruthy()
    expect(screen.queryByText(/I need the new/)).toBeNull()
    expect(screen.queryByText(/too strict/)).toBeNull()
  })
})
