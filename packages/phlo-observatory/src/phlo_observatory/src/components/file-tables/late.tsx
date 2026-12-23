/** Says that a file someone expects has not come. */
import { Said } from '@/components/ui/notice'
import { waitWords } from '@/lib/file-tables'
import type { FileTable } from '@/lib/data/api/file-tables'

export function FilesLate({ file }: { file: FileTable }) {
  if (!file.files_late || file.expect_within_hours === null) return null
  const wait = waitWords(file.expect_within_hours).toLowerCase()
  return (
    <Said tone="warn">
      {file.files.length
        ? `No new file came to ${file.folder} for more than ${wait}.`
        : `No file came to ${file.folder} yet, and one was due within ${wait}.`}
    </Said>
  )
}
