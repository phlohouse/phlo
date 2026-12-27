/** Runs a command that a page shows on the lakehouse's computer, and shows what it says. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { Bullets, HostProgress } from '@/components/host/change-dialog'
import { useTerminals } from '@/components/terminal/terminals'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { commandsIn, knownCommand } from '@/lib/commands'
import { startHelper } from '@/lib/data/api/host'
import { useHostJob } from '@/lib/use-host-job'
import { RunsContext } from '@/lib/use-runs'
import type { HostJobWithLines } from '@/lib/data/api/host'
import type { KnownCommand } from '@/lib/commands'
import type { Env } from '@/lib/data/types'

const HELPER = 'phlo helper start'

export function RunsProvider({
  env,
  children,
}: {
  env: Env
  children: React.ReactNode
}) {
  const router = useRouter()
  const terminals = useTerminals()
  const work = useHostJob(env, () => {
    void router.invalidate()
    void terminals?.look()
  })
  const [shown, setShown] = React.useState<{
    command: string
    known: KnownCommand
  } | null>(null)
  const access = terminals?.access
  const start = (command: string, known: KnownCommand) => {
    work.startOver()
    setShown({ command, known })
    if (!known.first)
      void work.ask({ kind: known.kind, details: known.details })
  }
  const runner = (command: string, as?: KnownCommand) => {
    // Only administrators may ask the computer for anything.
    if (!access) return null
    if (command === HELPER)
      return access.can_start_helper
        ? async () => {
            await startHelper({ data: { env } })
            await terminals.look()
            await router.invalidate()
          }
        : null
    const known = as ?? knownCommand(command)
    if (known?.onlyHere && access.not_from_here !== null) return null
    return known && (() => start(command, known))
  }
  return (
    <RunsContext.Provider value={runner}>
      {children}
      {shown ? (
        <RunDialog
          command={shown.command}
          first={shown.known.first}
          onlyHere={shown.known.onlyHere}
          work={work}
          onRun={() =>
            void work.ask({
              kind: shown.known.kind,
              details: shown.known.details,
            })
          }
          onClose={() => {
            setShown(null)
            work.startOver()
          }}
        />
      ) : null}
    </RunsContext.Provider>
  )
}

function RunDialog({
  command,
  first,
  onlyHere,
  work: { job, busy, away, error },
  onRun,
  onClose,
}: {
  command: string
  first?: Array<string>
  onlyHere?: true
  work: ReturnType<typeof useHostJob>
  onRun: () => void
  onClose: () => void
}) {
  const started = job !== null || busy
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle>
            <span className="font-mono text-[13px] [overflow-wrap:anywhere]">
              {command}
            </span>
          </DialogTitle>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-4">
          {started ? (
            <Answer job={job} away={away} isValue={onlyHere && !first} />
          ) : first ? (
            <Bullets points={first} />
          ) : null}
          {error ? <Said tone="bad">{error}</Said> : null}
          {busy ? null : <Next after={command} job={job} error={error} />}
        </DialogBody>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            {started ? 'Close' : 'Cancel'}
          </Button>
          {started && job?.state !== 'failed' ? null : (
            <Button disabled={busy} onClick={onRun}>
              {started || error ? 'Try again' : 'Run it'}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** How it is going and what it says. A password is there to be taken along. */
function Answer({
  job,
  away,
  isValue,
}: {
  job: HostJobWithLines | null
  away: boolean
  isValue?: boolean
}) {
  if (isValue && job?.state === 'done' && job.lines.length === 1)
    return <CommandLine command={job.lines[0]} prompt="" what="the value" />
  return (
    <HostProgress
      job={job}
      away={away}
      open
      doing="Running on the lakehouse’s computer"
      done={job?.lines.length ? 'Done.' : 'Done. It said nothing.'}
    />
  )
}

/** The commands that what it said tells someone to run now. */
function Next({
  after,
  job,
  error,
}: {
  after: string
  job: HostJobWithLines | null
  error: string | null
}) {
  const said = [error, job?.said, ...(job?.lines ?? [])].join('\n')
  const next = commandsIn(said).filter((one) => one !== after)
  return next.length ? (
    <div className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        Next
      </Heading>
      {next.map((one) => (
        <CommandLine key={one} command={one} />
      ))}
    </div>
  ) : null
}
