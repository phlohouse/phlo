/** The words of the pages about Excel workbooks, and what an address says. */
import { counted, suggestedName } from '@phlo/observatory'
import type { WorkbookFile, WorkbookLayout } from './api'

/** What Observatory gives a page: where it is, and what the address says after that. */
export type PageProps = {
  env: string
  /** The part of the address below the page's own. */
  path: string
  search: Record<string, unknown>
}

/** Something that the address says, if it says it in words. */
export const word = (value: unknown) =>
  typeof value === 'string' && value ? value : undefined

/** The way back to the layouts, above each page. */
export const layouts = {
  label: 'Excel',
  to: '/sources',
  search: { tab: 'workbooks' },
}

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
