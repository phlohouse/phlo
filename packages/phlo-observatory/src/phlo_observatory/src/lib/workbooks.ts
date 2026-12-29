/** The words of the pages about Excel workbooks. */
import { suggestedName } from './file-tables'
import { counted } from './words'
import type { WorkbookFile, WorkbookLayout } from './data/api/workbooks'

/** "Lab report 2026-12.xlsx" is about a "lab_report". */
export const layoutName = (filename: string) => {
  const name = suggestedName(filename).slice(0, 41).replace(/_+$/, '')
  return name === 'my_table' ? 'my_form' : name
}

export function layoutNameProblem(name: string, taken: Array<string>) {
  if (taken.includes(name)) return 'There is a layout with that name already.'
  return /^[a-z][a-z0-9_]{0,40}$/.test(name)
    ? null
    : 'Start with a letter. Use small letters, numbers and _ only.'
}

/** The workbooks that stop the load, those it goes on without, and those that fit. */
export const sorted = (files: Array<WorkbookFile>) => ({
  wrong: files.filter((file) => !file.left_out && file.problems.length),
  leftOut: files.filter((file) => file.left_out),
  fit: files.filter((file) => !file.left_out && !file.problems.length),
})

export function layoutWords({ files, tables }: WorkbookLayout) {
  const into = `${counted(
    files.filter((file) => !file.left_out).length,
    'workbook',
  )} into ${counted(tables.length, 'table')}`
  const { wrong, leftOut } = sorted(files)
  return [
    into,
    wrong.length && `${wrong.length} to correct`,
    leftOut.length && `${leftOut.length} left out`,
  ]
    .filter(Boolean)
    .join(', ')
}
