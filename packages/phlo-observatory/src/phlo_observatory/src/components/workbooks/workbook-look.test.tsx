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
              { name: 'visitor', type: 'str' },
              { name: 'pulse', type: 'float' },
              { name: 'fasted', type: 'bool' },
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

it('says so when a layout reads nothing', () => {
  render(<WorkbookLooked look={looked()} />)
  expect(screen.getByText(/This layout reads nothing/)).toBeTruthy()
})
