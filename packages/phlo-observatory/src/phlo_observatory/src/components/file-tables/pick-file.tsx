/** A button that lets someone choose a CSV file from their computer. */
import * as React from 'react'
import { MAX_CSV_BYTES } from '@/lib/data/api/uploads'
import { Button } from '@/components/ui/button'

function fileProblem(file: File) {
  if (!/\.csv$/i.test(file.name))
    return 'That is not a CSV file. In a spreadsheet, save it as CSV first.'
  if (file.size > MAX_CSV_BYTES)
    return 'That file is bigger than 10 MB. Split it into smaller files, or connect the place it comes from.'
  return file.size ? null : 'That file is empty.'
}

export function PickFile({
  onPick,
  onProblem,
  children,
  ...props
}: Omit<React.ComponentProps<typeof Button>, 'onClick'> & {
  onPick: (file: File) => void
  onProblem: (problem: string | null) => void
}) {
  const input = React.useRef<HTMLInputElement>(null)
  return (
    <>
      <input
        ref={input}
        type="file"
        accept=".csv,text/csv"
        aria-label="A CSV file from your computer"
        className="sr-only"
        tabIndex={-1}
        onChange={(event) => {
          const file = event.target.files?.[0]
          // Choosing the same file again has to count as well.
          event.target.value = ''
          if (!file) return
          const problem = fileProblem(file)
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
