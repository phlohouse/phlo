// @vitest-environment jsdom
/** Checks what a workbook shows: its rows, or what is wrong and where that is on the sheet. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeAll, expect, it } from 'vitest'
import { WorkbookLooked } from './workbook-look'
import type { WorkbookLook, WorkbookSheet } from '@/lib/data/api/workbooks'

beforeAll(() => {
  Element.prototype.scrollIntoView = () => {}
})
afterEach(cleanup)

const sheet = (
  name: string,
  label: string,
  problem: string | null = null,
): WorkbookSheet => ({
  name,
  picture: 'data:image/png;base64,AAAA',
  width: 200,
  height: 100,
  cut: false,
  ranges: [
    { label, ref: 'B2', problem, left: 50, top: 25, right: 100, bottom: 50 },
  ],
})
const looked = (change: Partial<WorkbookLook> = {}): WorkbookLook => ({
  filename: 'visit.xlsx',
  layout: 'site_visit',
  version: 'v1',
  reason: null,
  problems: [],
  tables: [],
  sheets: [],
  ...change,
})

it('shows the rows with words for their types, and a dash for an empty value', () => {
  render(
    <WorkbookLooked
      look={looked({
        tables: [
          {
            table: 'site_visit',
            columns: [
              { name: 'visitor', type: 'str', mark: null, part: null },
              { name: 'pulse', type: 'float', mark: null, part: null },
              { name: 'fasted', type: 'bool', mark: null, part: null },
            ],
            rows: [
              ['Ana', 61.5, false],
              [null, 70, true],
            ],
            row_count: 40,
          },
        ],
      })}
    />,
  )
  expect(screen.getByText('First 2 of 40 rows')).toBeTruthy()
  const table = screen.getByRole('table', { name: 'Rows for site_visit' })
  expect(
    within(table)
      .getAllByRole('columnheader')
      .map((head) => head.textContent),
  ).toEqual(['visitorText', 'pulseNumber', 'fastedYes or no'])
  expect(
    within(table)
      .getAllByRole('cell')
      .map((cell) => cell.textContent),
  ).toEqual(['Ana', '61.5', 'no', '–', '70', 'yes'])
})

it('opens on the sheet with something wrong, and marks the place that is picked', async () => {
  render(
    <WorkbookLooked
      look={looked({
        problems: [
          { field: 'visitor', ref: 'B2', message: 'no value' },
          { field: 'room', ref: 'B2', message: 'not a number' },
        ],
        sheets: [
          sheet('Notes', 'remark'),
          sheet('Visit', 'visitor', 'no value'),
          sheet('Place', 'room', 'not a number'),
        ],
      })}
    />,
  )
  expect(screen.getByText('2 things to correct')).toBeTruthy()
  expect(screen.getByRole('img').getAttribute('alt')).toContain('Visit')
  expect(screen.queryByText(/This layout reads nothing/)).toBeNull()

  const wrong = screen.getByRole('list', { name: 'What is wrong' })
  await userEvent.click(within(wrong).getByRole('button', { name: /room/ }))
  expect(screen.getByRole('img').getAttribute('alt')).toContain('Place')
  const place = screen.getByRole('button', { name: 'room, B2: not a number' })
  expect(place.getAttribute('aria-pressed')).toBe('true')
  expect(place.style.left).toBe('25%')
  expect(place.style.height).toBe('25%')

  await userEvent.click(place)
  expect(place.getAttribute('aria-pressed')).toBe('false')
})

it('points at the wrong cell of a table, and not at the table', async () => {
  const visit = sheet('Visit', 'readings')
  const cell = { left: 75, top: 25, right: 100, bottom: 30 }
  visit.ranges[0].ref = 'A6:C'
  visit.ranges.push({
    label: 'readings',
    ref: 'B7',
    problem: 'not a number',
    ...cell,
  })
  render(
    <WorkbookLooked
      look={looked({
        problems: [{ field: 'readings', ref: 'B7', message: 'not a number' }],
        sheets: [visit],
      })}
    />,
  )
  expect(screen.getByText('1 place')).toBeTruthy()
  const wrong = screen.getByRole('list', { name: 'What is wrong' })
  await userEvent.click(within(wrong).getByRole('button'))
  const pressed = (name: string) =>
    screen.getByRole('button', { name }).getAttribute('aria-pressed')
  expect(pressed('readings, B7: not a number')).toBe('true')
  expect(pressed('readings, A6:C')).toBe('false')
})

it('keeps a long list of problems short until someone asks', async () => {
  const problems = Array.from({ length: 30 }, (_, row) => ({
    field: 'readings',
    ref: `B${row + 7}`,
    message: 'not a number',
  }))
  render(<WorkbookLooked look={looked({ problems })} />)
  const wrong = screen.getByRole('list', { name: 'What is wrong' })
  expect(within(wrong).getAllByText('not a number')).toHaveLength(20)
  await userEvent.click(screen.getByRole('button', { name: 'Show all 30' }))
  expect(within(wrong).getAllByText('not a number')).toHaveLength(30)
})

it('says so when a layout reads nothing', () => {
  render(<WorkbookLooked look={looked()} />)
  expect(screen.getByText(/This layout reads nothing/)).toBeTruthy()
})
