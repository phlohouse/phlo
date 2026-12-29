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

/** The workbooks that keep the tables as they are, those with something wrong first. */
export const byProblem = (files: Array<WorkbookFile>) => [
  ...files.filter(({ problems }) => problems.length),
  ...files.filter(({ problems }) => !problems.length),
]

export function layoutWords({ files, tables }: WorkbookLayout) {
  const into = `${counted(files.length, 'workbook')} into ${counted(tables.length, 'table')}`
  const wrong = files.filter(({ problems }) => problems.length).length
  return wrong ? `${into}, ${wrong} to correct` : into
}
