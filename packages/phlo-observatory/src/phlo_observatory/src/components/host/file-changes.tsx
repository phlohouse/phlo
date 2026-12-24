/** The lines that change in the project's settings files, one file after the other. */
import { TextDiff } from '@/components/phlo/text-diff'
import { Fold } from '@/components/ui/fold'
import { settingsFiles } from '@/lib/words'
import type { FileChange } from '@/lib/data/api/host'

export function FileChanges({
  files,
  title,
}: {
  files: Array<FileChange>
  /** Says what happens to the files that it is given the names of. */
  title: (files: string) => string
}) {
  if (!files.length) return null
  return (
    <Fold title={title(settingsFiles(files.map(({ path }) => path)))}>
      <div className="flex flex-col gap-3">
        {files.map(({ path, before, after }) => (
          <TextDiff key={path} path={path} before={before} content={after} />
        ))}
      </div>
    </Fold>
  )
}
