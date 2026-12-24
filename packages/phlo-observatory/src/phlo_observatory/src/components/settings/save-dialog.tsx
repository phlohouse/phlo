/** Says what new settings do to the services, and saves them. */
import * as React from 'react'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { TextDiff } from '@/components/phlo/text-diff'
import { Fold } from '@/components/ui/fold'
import { Notice, Said } from '@/components/ui/notice'
import { getSettingsChange } from '@/lib/data/api/project-settings'
import {
  asCommand,
  forFile,
  labelOf,
  unsaved,
  valueOf,
  whatRestarts,
} from '@/lib/settings-list'
import { errorWords, sentence } from '@/lib/words'
import type { SettingsChange } from '@/lib/data/api/project-settings'
import type { HostJob } from '@/lib/data/api/host'
import type { Draft, Row } from '@/lib/settings-list'
import type { Env } from '@/lib/data/types'

/** What the lakehouse's computer says the change does, once it has looked. */
function useChange(env: Env, changes: Array<string>, helperRuns: boolean) {
  const [change, setChange] = React.useState<SettingsChange | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const asked = JSON.stringify(changes)
  React.useEffect(() => {
    if (!helperRuns) return
    let gone = false
    let timer: number
    const look = async () => {
      try {
        const seen = await getSettingsChange({
          data: { env, changes: JSON.parse(asked) as Array<string> },
        })
        if (gone) return
        if (seen.looking) timer = window.setTimeout(() => void look(), 700)
        else if (seen.result) setChange(seen.result)
        else setError(sentence(seen.said ?? 'It did not say what changes.'))
      } catch (reason) {
        if (!gone) setError(errorWords(reason))
      }
    }
    void look()
    return () => {
      gone = true
      window.clearTimeout(timer)
    }
  }, [env, asked, helperRuns])
  return { change, error }
}

export function SaveDialog({
  env,
  rows,
  draft,
  helperRuns,
  onClose,
  onDone,
}: {
  env: Env
  rows: Array<Row>
  draft: Draft
  helperRuns: boolean
  onClose: () => void
  onDone: (job: HostJob) => void
}) {
  // What is asked stays the same while the page behind it reads the new settings.
  const [asks] = React.useState(() => ({
    changes: forFile(rows, draft),
    lines: unsaved(rows, draft).map(
      (row) => `${row.title}: ${labelOf(row, valueOf(row, draft))}`,
    ),
  }))
  const { change, error } = useChange(env, asks.changes, helperRuns)
  return (
    <HostChangeDialog
      env={env}
      helperRuns={helperRuns}
      ready={change !== null}
      onClose={onClose}
      onDone={onDone}
      change={{
        kind: 'settings.set',
        details: { changes: asks.changes },
        title: 'Save the settings',
        changes: [...asks.lines, ...(change ? whatRestarts(change) : [])],
        stays: ['Your tables, and everything in them.'],
        command: asCommand(asks.changes),
        action: 'Save',
        doing: 'Saving the settings',
        done: 'The settings are saved.',
      }}
      after={
        error ? (
          <Notice tone="bad" className="whitespace-pre-line">
            {error}
          </Notice>
        ) : change ? (
          <Fold title="The lines that change in phlo.yaml">
            <TextDiff
              path="phlo.yaml"
              before={change.file.before}
              content={change.file.after}
            />
          </Fold>
        ) : helperRuns ? (
          <Said>Looking at what restarts.</Said>
        ) : null
      }
    />
  )
}
