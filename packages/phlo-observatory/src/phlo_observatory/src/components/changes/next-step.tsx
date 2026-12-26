/** The one thing to do next with a change, for whoever looks at it. */
import * as React from 'react'
import {
  editChange,
  moveChange,
  reviewChange,
  runChange,
} from '@/lib/data/api/changes'
import { isOver } from '@/lib/data/api/host'
import { isOpen } from '@/lib/models'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { sentence } from '@/lib/words'
import { Panel } from '@/components/activity/panel'
import { HostProgress } from '@/components/host/change-dialog'
import { useActionPermission } from '@/components/phlo/action-availability'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { Textarea } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import type { Acts } from '@/components/changes/use-change'
import type { Step } from '@/components/changes/confirm'
import type { Change } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

type Props = {
  env: Env
  change: Change
  acts: Acts
  onStep: (step: Step) => void
}

const doing: Record<string, { doing: string; done: string }> = {
  'changes.try': { doing: 'Trying it on a private copy', done: 'It was tried' },
  'changes.live': { doing: 'Putting it live', done: 'It is live' },
  'changes.undo': { doing: 'Undoing it', done: 'It is undone' },
}

export const isBusy = ({ job }: Pick<Change, 'job'>) =>
  job !== null && !isOver(job)

function Card({
  title,
  about,
  children,
}: {
  title: string
  about: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <>
      <Heading level={3}>{title}</Heading>
      <p className="m-0 leading-normal text-text-2">{about}</p>
      {children ? (
        <div className="flex flex-col gap-2 pt-1">{children}</div>
      ) : null}
    </>
  )
}

/** Says what has to be different, and sends the change back. */
function SendBack({
  env,
  change,
  acts,
  onClose,
}: Omit<Props, 'onStep'> & { onClose: () => void }) {
  const [said, setSaid] = React.useState('')
  return (
    <form
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        void acts
          .act(() =>
            reviewChange({
              data: {
                env,
                id: change.id,
                digest: change.digest,
                approved: false,
                said,
              },
            }),
          )
          .then((went) => went && onClose())
      }}
    >
      <Textarea
        aria-label="What should be different?"
        placeholder="What should be different?"
        rows={3}
        value={said}
        onChange={(event) => setSaid(event.target.value)}
      />
      <div className="flex gap-2">
        <Button type="submit" disabled={acts.busy || !said.trim()}>
          Send it back
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

function Try({ env, change, acts, second }: Props & { second?: boolean }) {
  return (
    <ActionButton
      operation="v1_change_try"
      variant={second ? 'outline' : 'default'}
      disabled={acts.busy}
      onClick={() =>
        void acts.act(() =>
          runChange({ data: { env, id: change.id, what: 'try' } }),
        )
      }
    >
      Try it
    </ActionButton>
  )
}

function Ask({ env, change, acts, first }: Props & { first?: boolean }) {
  return (
    <ActionButton
      operation="v1_change_ask"
      variant={first ? 'default' : 'outline'}
      disabled={acts.busy}
      onClick={() =>
        void acts.act(() =>
          moveChange({ data: { env, id: change.id, to: 'ask' } }),
        )
      }
    >
      Ask for a review
    </ActionButton>
  )
}

function PutLive({
  onStep,
  second,
  step = 'live',
}: Pick<Props, 'onStep'> & { second?: boolean; step?: 'live' | 'approve' }) {
  return (
    <ActionButton
      operation="v1_change_live"
      variant={second ? 'outline' : 'default'}
      onClick={() => onStep(step)}
    >
      {step === 'approve' ? 'Approve and put live' : 'Put it live'}
    </ActionButton>
  )
}

/** Someone was asked to look at it: for them, and for who wrote it. */
function InReview(props: Props) {
  const { change } = props
  const [sending, setSending] = React.useState(false)
  if (change.cannot_approve)
    return (
      <Card
        title="Waiting for a review"
        about={
          change.review_required
            ? 'Someone else has to approve it before it can go live.'
            : 'You can also put it live without one.'
        }
      >
        {change.review_required ? null : <PutLive {...props} second />}
      </Card>
    )
  return (
    <Card
      title="Put this live?"
      about={
        change.builds
          ? 'Its tables are built again straight away. People who read them see the old numbers until that is done.'
          : 'No table is built again for it.'
      }
    >
      {sending ? (
        <SendBack {...props} onClose={() => setSending(false)} />
      ) : (
        <>
          <PutLive {...props} step="approve" />
          {change.builds && !change.tries.some((run) => run.current) ? (
            <Try {...props} second />
          ) : null}
          <Button variant="outline" onClick={() => setSending(true)}>
            Ask for a change
          </Button>
        </>
      )}
    </Card>
  )
}

/** Not asked about yet, or sent back: it has to be tried. */
function InWriting(props: Props) {
  const { change } = props
  const run = change.tries.find((item) => item.current)
  const required = change.review_required
  const mayTry = useActionPermission('v1_change_try').allowed
  if (!change.builds)
    return (
      <Card
        title={required ? 'Ask someone to look at it' : 'Put it live?'}
        about="No table is built again for it, so there is nothing to try first."
      >
        {required ? null : <PutLive {...props} />}
        <Ask {...props} first={required} />
      </Card>
    )
  if (!mayTry && run?.status !== 'success')
    return (
      <Card
        title="Ask someone to try it"
        about="Trying it runs its SQL as your pipelines do, so that takes someone who may run them."
      >
        <Ask {...props} first />
      </Card>
    )
  if (!run)
    return (
      <Card
        title="Try it on a private copy"
        about="See which rows change, here and in the tables built from it. Nobody else notices."
      >
        <Try {...props} />
        {required ? null : <PutLive {...props} second />}
      </Card>
    )
  if (run.status !== 'success')
    return (
      <Card
        title="Change it, then try again"
        about="What went wrong is on this page."
      >
        <Try {...props} />
      </Card>
    )
  return (
    <Card
      title="Is this what you expected?"
      about={
        required
          ? 'If so, ask someone to look at it. The numbers on this page go with it.'
          : 'If so, put it live. You can undo it.'
      }
    >
      {required ? null : <PutLive {...props} />}
      <Ask {...props} first={required} />
    </Card>
  )
}

function Open(props: Props) {
  const { change } = props
  if (change.contents.some((file) => file.moved)) return null
  if (change.state === 'review') return <InReview {...props} />
  if (change.state !== 'approved') return <InWriting {...props} />
  return (
    <Card
      title="Put it live?"
      about={`${change.decision?.by ?? 'Someone'} approved it.`}
    >
      <PutLive {...props} />
    </Card>
  )
}

function Finished({ change, onStep }: Props) {
  const zone = useTimeZone()
  const step = change.undone ?? change.live
  if (!step)
    return (
      <Card
        title="Thrown away"
        about="It never went live, and nothing in the project changed."
      />
    )
  return (
    <>
      <Card
        title={change.undone ? 'Undone' : 'It is live'}
        about={`${step.by}, ${dayAndClock(step.at, zone)}${step.commit ? `, commit ${step.commit.slice(0, 7)}` : ''}`}
      />
      {step.build === 'failed' ? (
        <Notice tone="bad">
          The text is {change.undone ? 'back' : 'live'}, but its tables were not
          built again. {sentence(step.said ?? '')}
        </Notice>
      ) : null}
      {change.undone ? null : (
        <ActionButton
          operation="v1_change_undo"
          variant="outline"
          onClick={() => onStep('undo')}
        >
          Undo it
        </ActionButton>
      )}
    </>
  )
}

export function NextStep(props: Props) {
  const { env, change, acts } = props
  const { job } = change
  const moved = isOpen(change) && change.contents.some((file) => file.moved)
  const failed = job && isOver(job) && job.state !== 'done' ? job : null
  // A try that ran says itself what went wrong with it.
  const told =
    failed?.kind === 'changes.try'
      ? change.tries.some((run) => run.current)
      : failed && !isOpen(change)
  return (
    <Panel
      aria-label="What to do next"
      className="flex min-w-0 flex-col gap-2.5 p-4"
    >
      {job && isBusy(change) ? (
        <HostProgress
          job={job}
          {...(doing[job.kind] ?? { doing: 'Working on it', done: 'Done' })}
        />
      ) : (
        <>
          {failed && !told ? (
            <HostProgress job={failed} doing="" done="" />
          ) : null}
          {isOpen(change) ? <Open {...props} /> : <Finished {...props} />}
          {moved ? (
            <Card
              title="The live model changed since"
              about="Someone put another text live after this one was written. Compare yours with it first, so that theirs isn’t lost."
            >
              <ActionButton
                operation="v1_change_edit"
                disabled={acts.busy}
                onClick={() =>
                  void acts.act(() =>
                    editChange({
                      data: {
                        env,
                        id: change.id,
                        digest: change.digest,
                        take_live: true,
                      },
                    }),
                  )
                }
              >
                Compare with what is live now
              </ActionButton>
            </Card>
          ) : null}
        </>
      )}
      <Said tone="bad">{acts.error}</Said>
    </Panel>
  )
}
