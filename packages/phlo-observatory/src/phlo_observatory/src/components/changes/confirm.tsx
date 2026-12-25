/** Before a change goes live or is undone: what that does, and what it leaves alone. */
import { reviewChange, runChange } from '@/lib/data/api/changes'
import { tableOf } from '@/lib/changes'
import { are, counted, listed } from '@/lib/words'
import { FromATerminal, Points } from '@/components/host/change-dialog'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Said } from '@/components/ui/notice'
import type { Acts } from '@/components/changes/use-change'
import type { Change } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

export type Step = 'live' | 'approve' | 'undo'

/** "a.sql gets the new text", "a.sql and a.yml are removed again" */
function files(change: Change, step: Step) {
  const count = change.contents.length
  const verb = change.new_model
    ? `${are(count, 'is', 'are')} ${step === 'undo' ? 'removed again' : 'added to the project'}`
    : step === 'undo'
      ? `${are(count, 'says', 'say')} what ${are(count, 'it', 'they')} said before`
      : `${are(count, 'gets', 'get')} the new text`
  return `${listed(change.contents.map((file) => file.path))} ${verb}.`
}

/** The tables that are built again, as far as a try or the first time told. */
function builds(change: Change, step: Step) {
  const name = tableOf(change.model)
  if (!change.builds)
    return 'No table is built again. Pages show the new text straight away.'
  if (change.new_model)
    return step === 'undo'
      ? `${name} is not built any more. The table itself stays until someone deletes it.`
      : `A new table is built: ${name}.`
  const tables =
    change.live?.assets ??
    change.tries.find((run) => run.current)?.assets.map((asset) => asset.key)
  return tables?.length
    ? `${counted(tables.length, 'table')} ${tables.length === 1 ? 'is' : 'are'} built again: ${listed(tables.map(tableOf))}.`
    : 'Its table, and the tables built from it, are built again.'
}

const words = {
  live: {
    title: 'Put it live',
    action: 'Put it live',
    operation: 'v1_change_live',
  },
  approve: {
    title: 'Approve it and put it live',
    action: 'Approve and put live',
    operation: 'v1_change_review',
  },
  undo: { title: 'Undo it', action: 'Undo it', operation: 'v1_change_undo' },
}

export function ConfirmStep({
  env,
  change,
  step,
  acts: { act, busy, error },
  onClose,
}: {
  env: Env
  change: Change
  step: Step
  acts: Acts
  onClose: () => void
}) {
  const { title, action, operation } = words[step]
  const data = { env, id: change.id }
  const go = async () => {
    const went = await act(
      ...(step === 'approve'
        ? [
            () =>
              reviewChange({
                data: { ...data, approved: true, digest: change.digest },
              }),
          ]
        : []),
      () =>
        runChange({ data: { ...data, what: step === 'undo' ? step : 'live' } }),
    )
    if (went) onClose()
  }
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-4">
          <Points
            title="What will change"
            points={[files(change, step), builds(change, step)]}
          />
          <Points
            title="What stays the same"
            points={[
              'Tables that don’t depend on it, what was loaded, and every schedule.',
              step === 'undo'
                ? 'This page, with what people said on it.'
                : change.new_model
                  ? 'You can undo this.'
                  : 'What it said before is kept, so you can undo this.',
            ]}
          />
          <FromATerminal
            command={`phlo change ${step === 'undo' ? 'undo' : 'live'} ${change.id}`}
            helperRuns
            onRun={busy ? null : () => void go()}
          />
          <Said tone="bad">{error}</Said>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <ActionButton
            operation={operation}
            disabled={busy}
            onClick={() => void go()}
          >
            {busy ? 'Asking…' : action}
          </ActionButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
