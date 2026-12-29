/** Checks what a workbook and its layout are called, and what an edit keeps. */
import { describe, expect, it } from 'vitest'
import {
  byProblem,
  layoutName,
  layoutNameProblem,
  layoutWords,
} from './workbooks'
import type { WorkbookFile, WorkbookLayout } from './data/api/workbooks'

const file = (name: string, problems: WorkbookFile['problems'] = []) => ({
  name,
  byte_count: 1,
  modified_at: '2026-12-01T00:00:00Z',
  problems,
})
const wrong = file('b.xlsx', [{ field: 'day', ref: 'B2', message: 'no value' }])

describe('Excel workbooks', () => {
  it('names a layout after its first workbook', () => {
    expect(layoutName('Lab report 2026-12-01.xlsx')).toBe('lab_report')
    expect(layoutName('2026.XLSM')).toBe('my_form')
    expect(layoutName(`${'long '.repeat(20)}.xlsx`)).toMatch(/^[a-z_]{1,41}$/)
  })

  it('says why a layout cannot have a name', () => {
    expect(layoutNameProblem('lab_report', [])).toBeNull()
    expect(layoutNameProblem('lab_report', ['lab_report'])).toMatch(/already/)
    expect(layoutNameProblem('Lab', [])).toMatch(/small letters/)
  })

  it('puts workbooks to correct first and counts them', () => {
    const files = [file('a.xlsx'), wrong]
    expect(byProblem(files).map(({ name }) => name)).toEqual([
      'b.xlsx',
      'a.xlsx',
    ])
    const layout = { files, tables: [{}] } as WorkbookLayout
    expect(layoutWords(layout)).toBe('2 workbooks into 1 table, 1 to correct')
  })
})
