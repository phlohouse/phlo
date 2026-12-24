/** A change to the lakehouse itself: what it does, what it leaves alone, and how it goes. */
import * as React from 'react'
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
}) {
  const { job, busy, away, error, ask, startOver } = useHostJob(env, onDone)
  const finished = job !== null && isOver(job)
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
            />
          ) : (
            <>
              {children}
              <Points title="What will change" points={change.changes} />
              {after}
              <Points title="What stays the same" points={change.stays} />
              <FromATerminal command={change.command} helperRuns={helperRuns} />
              {error ? <Said tone="bad">{error}</Said> : null}
            </>
          )}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {finished || busy ? 'Close' : 'Cancel'}
          </Button>
          {finished && job.state === 'done' ? null : (
            <Button
              disabled={busy || !helperRuns || !ready}
              onClick={() =>
                // Something was filled in, and that may be what was wrong.
                finished && children
                  ? startOver()
                  : void ask({ kind: change.kind, details: change.details })
              }
            >
              {busy
                ? change.doing
                : finished
                  ? children
                    ? 'Change it'
                    : 'Try again'
                  : change.action}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function FromATerminal({
  command,
  helperRuns,
}: {
  command: string
  helperRuns: boolean
}) {
  return helperRuns ? (
    <div className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        The same from a terminal
      </Heading>
      <CommandLine command={command} />
    </div>
  ) : (
    <Notice tone="warn" className="flex flex-col gap-2">
      <span>
        phlo cannot do this from here now: its helper on the lakehouse’s
        computer is not running. Start it in the project’s folder there, or make
        the change there yourself.
      </span>
      <CommandLine command="phlo helper start" />
      <CommandLine command={command} />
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
function Lines({ lines }: { lines: Array<string> }) {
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
      className="m-0 max-h-64 shrink-0 overflow-auto rounded-lg bg-sunken px-3 py-2 font-mono text-[12px] leading-relaxed whitespace-pre-wrap"
    >
      {lines.join('\n')}
    </pre>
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
function WhatItSays({ job }: { job: HostJobWithLines | null }) {
  if (!job?.lines.length) return null
  return job.state === 'done' ? (
    <Fold title="What it said">
      <Lines lines={job.lines} />
    </Fold>
  ) : (
    <Lines lines={job.lines} />
  )
}

/** How something the lakehouse's computer does is going, with what it says. */
export function HostProgress({
  job,
  away = false,
  doing,
  done,
}: {
  job: HostJobWithLines | null
  away?: boolean
  doing: string
  done: string
}) {
  const said = !job
    ? 'Asking the lakehouse’s computer.'
    : job.state === 'waiting'
      ? 'Waiting for its turn.'
      : job.state === 'running'
        ? away
          ? 'These pages lost sight of it for a moment, which can happen while services restart. It goes on.'
          : `${doing}. It goes on if you leave this page.`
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
      <WhatItSays job={job} />
    </>
  )
}
