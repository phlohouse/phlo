/** A button that lets someone choose a file from their computer. */
import * as React from 'react'
import { FileInput } from '@/components/ui/input'
import { MAX_CSV_BYTES } from '@/lib/data/api/uploads'
import { Button } from '@/components/ui/button'

/** A kind of file, and what to say about one that cannot be used. */
export type FileKind = {
  label: string
  accept: string
  ends: RegExp
  most: number
  other: string
  big: string
}

const csv: FileKind = {
  label: 'A CSV file from your computer',
  accept: '.csv,text/csv',
  ends: /\.csv$/i,
  most: MAX_CSV_BYTES,
  other:
    'That is not a CSV file. In a spreadsheet, save it as CSV first. What else you can load is under Sources, Add a source.',
  big: 'That file is bigger than 10 MB. Split it into smaller files, or connect the place it comes from.',
}

/** Why this file cannot be used, or null. */
export function fileProblem(file: File, kind: FileKind) {
  const { ends, most, other, big } = kind
  if (!ends.test(file.name)) return other
  if (file.size > most) return big
  return file.size ? null : 'That file is empty.'
}

export function PickFile({
  kind = csv,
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
        accept={kind.accept}
        aria-label={kind.label}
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
