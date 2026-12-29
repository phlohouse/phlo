/** What can be done next with a change, in its header, for whoever looks at it. */
import { UndoIcon } from 'lucide-react'
import { failing, thing } from '@/lib/changes'
import { isOpen } from '@/lib/models'
import { number } from '@/lib/words'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import type { Moves } from '@/components/changes/use-moves'
import type { Change, ChangeTry } from '@/lib/data/api/changes'

/** Someone was asked to look at it, and whoever looks at the page may be that person. */
export const reviews = (change: Change) =>
  change.state === 'review' && !change.cannot_approve

/** Another text went live after this one was written. */
export const isMoved = (change: Change) =>
  isOpen(change) && change.contents.some((file) => file.moved)

/** "Put it live", "Put 3 live" */
const putWords = ({ models }: Change, without = 0) =>
  models.length > 1
    ? `Put ${number(models.length - without)} live`
    : 'Put it live'

type Props = {
  change: Change
  run: ChangeTry | null
  moves: Moves
  /** The plan is on the page, so its button does it. */
  planned: boolean
  onPlan: () => void
  onNotYet: () => void
  onSendBack: () => void
  onUndo: () => void
}

function Finished({ change, moves, onUndo }: Props) {
  const left = change.models.filter(({ undone }) => !undone).length
  return change.state === 'live' ? (
    <ActionButton
      operation="v1_change_undo"
      variant="outline"
      disabled={moves.busy}
      onClick={onUndo}
    >
      <UndoIcon />{' '}
      {left > 1
        ? `Undo ${thing({ models: change.models.slice(0, left) })}`
        : 'Undo it'}
    </ActionButton>
  ) : null
}

/** The plan is read, and this puts it live. */
function Planned({ change, run, moves, onNotYet, onSendBack }: Props) {
  const approve = reviews(change)
  const waits =
    change.review_required && !approve && change.state !== 'approved'
  return (
    <>
      {approve ? (
        <Button variant="outline" onClick={onSendBack}>
          Ask for a change
        </Button>
      ) : (
        <Button variant="ghost" onClick={onNotYet}>
          Not yet
        </Button>
      )}
      {approve && change.builds && !run?.current ? <Try moves={moves} /> : null}
      {waits ? (
        change.state === 'review' ? null : (
          <Ask moves={moves} />
        )
      ) : (
        <ActionButton
          operation={approve ? 'v1_change_review' : 'v1_change_live'}
          disabled={moves.busy || failing(change, run).length > 0}
          onClick={() => void moves.putLive(approve)}
        >
          {moves.busy
            ? 'Asking…'
            : approve
              ? 'Approve and put live'
              : putWords(change)}
        </ActionButton>
      )}
    </>
  )
}

function Try({ moves, first }: { moves: Moves; first?: boolean }) {
  return (
    <ActionButton
      operation="v1_change_try"
      variant={first ? 'default' : 'outline'}
      disabled={moves.busy}
      onClick={() => void moves.tryIt()}
    >
      Try it
    </ActionButton>
  )
}

function Ask({ moves, quiet }: { moves: Moves; quiet?: boolean }) {
  return (
    <ActionButton
      operation="v1_change_ask"
      variant={quiet ? 'ghost' : 'default'}
      disabled={moves.busy}
      onClick={() => void moves.askForReview()}
    >
      Ask for a review
    </ActionButton>
  )
}

function InWriting({ change, run, moves, onPlan }: Props) {
  const required = change.review_required
  const plan = (first: boolean) =>
    required ? null : (
      <ActionButton
        operation="v1_change_live"
        variant={first ? 'default' : 'outline'}
        disabled={moves.busy}
        onClick={onPlan}
      >
        {putWords(change)}
      </ActionButton>
    )
  const bad = failing(change, run)
  const works = !change.builds || (run?.current && run.status === 'success')
  if (bad.length)
    return (
      <>
        <Ask moves={moves} quiet />
        {bad.length < change.models.length ? (
          <ActionButton
            operation="v1_change_leave_out"
            variant="outline"
            disabled={moves.busy}
            onClick={() =>
              void moves
                .leaveOut(bad.map(({ model }) => model))
                .then((went) => went && onPlan())
            }
          >
            {required ? 'Go on' : putWords(change, bad.length)} without{' '}
            {bad.length === 1 ? 'it' : 'them'}
          </ActionButton>
        ) : null}
        <Button disabled title="Not while one of them can’t be built">
          {putWords(change)}
        </Button>
      </>
    )
  if (works)
    return (
      <>
        <Ask moves={moves} quiet={!required} />
        {plan(true)}
      </>
    )
  // Trying it runs its SQL as the pipelines do, so not everyone may.
  if (!moves.mayTry) return <Ask moves={moves} />
  return (
    <>
      {plan(false)}
      <Try moves={moves} first />
    </>
  )
}

export function Actions(props: Props) {
  const { change, moves, planned, onPlan } = props
  if (!isOpen(change)) return <Finished {...props} />
  if (isMoved(change))
    return (
      <ActionButton
        operation="v1_change_edit"
        disabled={moves.busy}
        onClick={() => void moves.compareWithLive()}
      >
        Compare with what is live now
      </ActionButton>
    )
  if (planned) return <Planned {...props} />
  if (change.state === 'draft' || change.state === 'sent_back')
    return <InWriting {...props} />
  return change.state === 'review' &&
    change.review_required &&
    change.cannot_approve ? null : (
    <ActionButton operation="v1_change_live" onClick={onPlan}>
      {reviews(change) ? 'See what goes live' : putWords(change)}
    </ActionButton>
  )
}
