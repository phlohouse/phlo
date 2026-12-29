/** Checks what a workbook and its layout are called, and what an edit keeps. */
import { describe, expect, it } from 'vitest'
import { layoutName, layoutNameProblem, layoutWords, sorted } from './workbooks'
import type { WorkbookFile, WorkbookLayout } from './data/api/workbooks'

const file = (name: string, problems: WorkbookFile['problems'] = []) => ({
  name,
  byte_count: 1,
  modified_at: '2026-12-01T00:00:00Z',
  problems,
  left_out: false,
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

  it('tells the workbooks that stop a load from those it goes on without', () => {
    const files = [file('a.xlsx'), wrong]
    const words = (all: Array<WorkbookFile>) =>
      layoutWords({ files: all, tables: [{}] } as WorkbookLayout)
    expect(words(files)).toBe('2 workbooks into 1 table, 1 to correct')
    const without = [files[0], { ...wrong, left_out: true }]
    expect(sorted(without)).toEqual({
      wrong: [],
      leftOut: [without[1]],
      fit: [files[0]],
    })
    expect(words(without)).toBe('1 workbook into 1 table, 1 left out')
  })
})
