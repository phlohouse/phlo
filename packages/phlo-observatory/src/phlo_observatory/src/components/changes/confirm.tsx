/** Before a change is undone, all of it or one model: what that does, and what it leaves alone. */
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
import type { Moves } from '@/components/changes/use-moves'
import type { Change } from '@/lib/data/api/changes'

/** What is undone, or everything. */
export type Undo = { model?: string }

function points(change: Change, model?: string) {
  const undone = change.models.filter((item) =>
    model ? item.model === model : !item.undone,
  )
  const names = new Set(undone.map((item) => item.model))
  const files = change.contents.filter((file) => names.has(file.model))
  const [added, edited] = [
    files.filter(({ before }) => before === null),
    files.filter(({ before }) => before !== null),
  ]
  const fresh = undone.filter((item) => item.builds && item.new)
  const again = undone.filter((item) => item.builds && !item.new)
  return [
    edited.length
      ? `${listed(edited.map(({ path }) => path))} ${are(edited.length, 'says', 'say')} what ${are(edited.length, 'it', 'they')} said before.`
      : '',
    added.length
      ? `${listed(added.map(({ path }) => path))} ${are(added.length, 'is', 'are')} removed again.`
      : '',
    again.length
      ? `${listed(again.map((item) => tableOf(item.model)))} and what is built from ${are(again.length, 'it', 'them')} ${are(again.length, 'is', 'are')} built again.`
      : '',
    fresh.length
      ? `${listed(fresh.map((item) => tableOf(item.model)))} ${are(fresh.length, 'is', 'are')} not built any more. The ${fresh.length === 1 ? 'table itself stays' : 'tables themselves stay'} until someone deletes ${are(fresh.length, 'it', 'them')}.`
      : '',
    again.length || fresh.length
      ? ''
      : 'No table is built again. Pages show the old text straight away.',
  ].filter(Boolean)
}

export function ConfirmUndo({
  change,
  undo: { model },
  moves,
  onClose,
}: {
  change: Change
  undo: Undo
  moves: Moves
  onClose: () => void
}) {
  const left = change.models.filter((item) => !item.undone)
  const what =
    model && left.length > 1
      ? `Undo ${tableOf(model)}`
      : left.length > 1
        ? `Undo all ${left.length}`
        : 'Undo it'
  const go = () => void moves.undo(model).then((went) => went && onClose())
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{what}</DialogTitle>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-4">
          <Points title="What will change" points={points(change, model)} />
          <Points
            title="What stays the same"
            points={[
              ...(model && left.length > 1
                ? [
                    `The other ${left.length === 2 ? 'model stays' : `${counted(left.length - 1, 'model')} stay`} live.`,
                  ]
                : []),
              'Tables that don’t depend on it, what was loaded, and every schedule.',
              'This page, with what people said on it.',
            ]}
          />
          <FromATerminal
            command={`phlo change undo ${change.id}${model ? ` --model ${model}` : ''}`}
            helperRuns
            onRun={moves.busy ? null : go}
          />
          <Said tone="bad">{moves.error}</Said>
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <ActionButton
            operation="v1_change_undo"
            disabled={moves.busy}
            onClick={go}
          >
            {moves.busy ? 'Asking…' : what}
          </ActionButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
