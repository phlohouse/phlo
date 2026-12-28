/** A button that lets someone choose a file from their computer. */
import * as React from 'react'
import { FileInput } from '@/components/ui/input'
import { MAX_CSV_BYTES } from '@/lib/data/api/uploads'
import { MAX_WORKBOOK_BYTES } from '@/lib/data/api/workbooks'
import { Button } from '@/components/ui/button'

const kinds = {
  csv: {
    label: 'A CSV file from your computer',
    accept: '.csv,text/csv',
    ends: /\.csv$/i,
    most: MAX_CSV_BYTES,
    other:
      'That is not a CSV file. In a spreadsheet, save it as CSV first. Workbooks with a layout of their own go under Sources, Add a source.',
    big: 'That file is bigger than 10 MB. Split it into smaller files, or connect the place it comes from.',
  },
  excel: {
    label: 'An Excel workbook from your computer',
    accept:
      '.xlsx,.xlsm,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    ends: /\.xls[xm]$/i,
    most: MAX_WORKBOOK_BYTES,
    other:
      'Choose an .xlsx or .xlsm workbook. Excel saves an older one as that.',
    big: 'That workbook is bigger than 10 MB.',
  },
}
export type FileKind = keyof typeof kinds

/** Why this file cannot be used, or null. */
export function fileProblem(file: File, kind: FileKind) {
  const { ends, most, other, big } = kinds[kind]
  if (!ends.test(file.name)) return other
  if (file.size > most) return big
  return file.size ? null : 'That file is empty.'
}

export function PickFile({
  kind = 'csv',
  onPick,
  onProblem,
  children,
  ...props
}: Omit<React.ComponentProps<typeof Button>, 'onClick'> & {
  kind?: FileKind
  onPick: (file: File) => void
  onProblem: (problem: string | null) => void
}) {
  const input = React.useRef<HTMLInputElement>(null)
  return (
    <>
      <FileInput
        ref={input}
        accept={kinds[kind].accept}
        aria-label={kinds[kind].label}
        onChange={(event) => {
          const file = event.target.files?.[0]
          // Choosing the same file again has to count as well.
          event.target.value = ''
          if (!file) return
          const problem = fileProblem(file, kind)
          onProblem(problem)
          if (!problem) onPick(file)
        }}
      />
      <Button {...props} onClick={() => input.current?.click()}>
        {children}
      </Button>
    </>
  )
}
