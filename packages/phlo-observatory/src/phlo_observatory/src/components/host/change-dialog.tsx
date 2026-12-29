/** A change to the lakehouse itself: what it does, what it leaves alone, and how it goes. */
import * as React from 'react'
import { CheckIcon, LoaderCircleIcon, XIcon } from 'lucide-react'
import { CommandLine } from '@/components/activity/command-line'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Fold } from '@/components/ui/fold'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import { isOver } from '@/lib/data/api/host'
import { cn } from '@/lib/utils'
import { sentence } from '@/lib/words'
import { useHostJob } from '@/lib/use-host-job'
import type { HostJob, HostJobWithLines } from '@/lib/data/api/host'
import type { HostAsk } from '@/lib/use-host-job'
import type { Env } from '@/lib/data/types'

export type HostChange = HostAsk & {
  title: string
  changes: Array<string>
  stays: Array<string>
  /** The same change from a terminal. */
  command: string
  /** What the button says. */
  action: string
  doing: string
  done: string
  /** Every line it says is a step, so the page marks which ones are done. */
  inSteps?: boolean
}

export function HostChangeDialog({
  env,
  change,
  helperRuns,
  ready = true,
  onClose,
  onDone,
  children,
  after,
  next,
}: {
  env: Env
  change: HostChange
  helperRuns: boolean
  /** Whether what the change needs to know is filled in. */
  ready?: boolean
  onClose: () => void
  onDone: (job: HostJob) => void
  /** What the change needs to know first. */
  children?: React.ReactNode
  /** More about what it changes. */
  after?: React.ReactNode
  /** What comes after it, once it is done. */
  next?: React.ReactNode
}) {
  const { job, busy, away, error, ask, startOver } = useHostJob(env, onDone)
  const finished = job !== null && isOver(job)
  const go = () => void ask({ kind: change.kind, details: change.details })
  const can = helperRuns && ready
  const again = afterwards(children)
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{change.title}</DialogTitle>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-4">
          {job || busy ? (
            <HostProgress
              job={job}
              away={away}
              doing={change.doing}
              done={change.done}
              inSteps={change.inSteps}
            />
          ) : (
            <>
              {children}
              <Points title="What will change" points={change.changes} />
              {after}
              <Points title="What stays the same" points={change.stays} />
              <FromATerminal
                command={change.command}
                helperRuns={helperRuns}
                onRun={can ? go : null}
              />
              {error ? <Said tone="bad">{error}</Said> : null}
            </>
          )}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {finished || busy ? 'Close' : 'Cancel'}
          </Button>
          {finished && job.state === 'done' ? (
            next
          ) : (
            <Button
              disabled={busy || !can}
              onClick={() =>
                // Something was filled in, and that may be what was wrong.
                finished && children ? startOver() : go()
              }
            >
              {buttonWords(change, busy, job, again)}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** Nothing is being done while nobody is there to do it, whatever was asked. */
function buttonWords(
  { doing, action }: HostChange,
  busy: boolean,
  job: HostJob | null,
  again: string,
) {
  if (busy && !job?.left_alone) return doing
  return job && isOver(job) ? again : action
}

/** Where something was filled in, that may be what was wrong. */
const afterwards = (filled: React.ReactNode) =>
  filled ? 'Change it' : 'Try again'

export function FromATerminal({
  command,
  helperRuns,
  onRun,
}: {
  command: string
  helperRuns: boolean
  /** Does the same here, or null while that cannot be done. */
  onRun: (() => void) | null
}) {
  return helperRuns ? (
    <div className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        The same from a terminal
      </Heading>
      <CommandLine command={command} onRun={onRun} />
    </div>
  ) : (
    <Notice tone="warn" className="flex flex-col gap-2">
      <span>
        phlo cannot do this from here now: its helper on the lakehouse’s
        computer is not running. Start it in the project’s folder there, or make
        the change there yourself.
      </span>
      <CommandLine command="phlo helper start" />
      <CommandLine command={command} onRun={null} />
    </Notice>
  )
}

export function Points({
  title,
  points,
}: {
  title: string
  points: Array<string>
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        {title}
      </Heading>
      <Bullets points={points} />
    </div>
  )
}

export function Bullets({ points }: { points: Array<string> }) {
  return (
    <ul className="m-0 flex list-disc flex-col gap-1 pl-4 text-[13px] leading-normal [overflow-wrap:anywhere]">
      {points.map((point) => (
        <li key={point}>{point}</li>
      ))}
    </ul>
  )
}

/** Keeps the newest line in sight, unless someone scrolled up to read. */
function Lines({ lines, tall }: { lines: Array<string>; tall?: boolean }) {
  const box = React.useRef<HTMLPreElement>(null)
  const follows = React.useRef(true)
  React.useEffect(() => {
    if (box.current && follows.current)
      box.current.scrollTop = box.current.scrollHeight
  }, [lines.length])
  return (
    <pre
      ref={box}
      aria-label="What it says"
      onScroll={({ currentTarget: at }) => {
        follows.current = at.scrollHeight - at.scrollTop - at.clientHeight < 24
      }}
      className={cn(
        'm-0 shrink-0 overflow-auto rounded-lg bg-sunken px-3 py-2 font-mono text-[12px] leading-relaxed whitespace-pre-wrap',
        tall ? 'max-h-[60vh]' : 'max-h-64',
      )}
    >
      {lines.join('\n')}
    </pre>
  )
}

/** Each step on its own line: the ones that are done, and the one it is at. */
export function Steps({
  lines,
  state,
}: {
  lines: Array<string>
  state: HostJob['state']
}) {
  return (
    <ol
      aria-label="What it says"
      className="m-0 flex list-none flex-col gap-1 p-0 text-[13px]"
    >
      {lines.map((line, at) => {
        const last = at === lines.length - 1
        const [Icon, tone, says] =
          !last || state === 'done'
            ? [CheckIcon, 'text-ok-text', 'Done']
            : state === 'running'
              ? [LoaderCircleIcon, 'animate-spin text-primary', 'Going on now']
              : [XIcon, 'text-bad-text', 'Stopped here']
        return (
          <li key={at} className="flex min-w-0 items-start gap-2">
            <Icon
              role="img"
              aria-label={says}
              className={cn('mt-[3px] size-3.5 shrink-0', tone)}
            />
            <span className="min-w-0 [overflow-wrap:anywhere]">{line}</span>
          </li>
        )
      })}
    </ol>
  )
}

/** It is done, and there is still something to know about it. */
function DoneWithWarnings({ job }: { job: HostJobWithLines | null }) {
  return job?.state === 'done' && job.said ? (
    <Notice tone="warn" className="whitespace-pre-line">
      {sentence(job.said)}
    </Notice>
  ) : null
}

/** In sight while it works or went wrong, and folded once it is done. */
function WhatItSays({
  job,
  open,
  inSteps = false,
}: {
  job: HostJobWithLines | null
  open: boolean
  inSteps?: boolean
}) {
  if (!job?.lines.length) return null
  if (inSteps && job.state !== 'done')
    return <Steps lines={job.lines} state={job.state} />
  return job.state === 'done' && !open ? (
    <Fold title="What it said">
      <Lines lines={job.lines} />
    </Fold>
  ) : (
    <Lines lines={job.lines} tall={open} />
  )
}

/** Nobody works on it any more. Once the helper is back, it says how far this came. */
function LeftAlone({ job }: { job: HostJobWithLines }) {
  return (
    <>
      <Notice tone="warn" className="flex flex-col gap-2">
        <span>
          {job.state === 'waiting'
            ? 'This has not started: phlo’s helper on the lakehouse’s computer stopped. It starts when the helper runs again.'
            : 'phlo’s helper on the lakehouse’s computer stopped before this was finished, so it may be half done. Start the helper again to see how far it came, and to try again.'}
        </span>
        <CommandLine command="phlo helper start" />
      </Notice>
      <WhatItSays job={job} open={false} />
    </>
  )
}

const goesOn = (doing: string, away: boolean) =>
  away
    ? 'These pages lost sight of it for a moment, which can happen while services restart. It goes on.'
    : `${doing ? `${doing}. ` : ''}It goes on if you leave this page.`

/** How something the lakehouse's computer does is going, with what it says. */
export function HostProgress({
  job,
  away = false,
  doing,
  done,
  open = false,
  inSteps,
}: {
  job: HostJobWithLines | null
  away?: boolean
  /** What it said is the answer, so it stays in sight when it is done. */
  open?: boolean
  /** Empty where a heading above it says so. */
  doing: string
  done: string
  inSteps?: boolean
}) {
  if (job?.left_alone) return <LeftAlone job={job} />
  const said = !job
    ? 'Asking the lakehouse’s computer.'
    : job.state === 'waiting'
      ? 'Waiting for its turn.'
      : job.state === 'running'
        ? goesOn(doing, away)
        : job.state === 'done'
          ? done
          : null
  return (
    <>
      {said ? (
        <Said tone={job?.state === 'done' ? 'ok' : 'quiet'}>{said}</Said>
      ) : (
        <Notice tone="bad" className="whitespace-pre-line">
          {sentence(job?.said ?? 'It did not work.')}
        </Notice>
      )}
      <DoneWithWarnings job={job} />
      <WhatItSays job={job} open={open} inSteps={inSteps} />
    </>
  )
}
