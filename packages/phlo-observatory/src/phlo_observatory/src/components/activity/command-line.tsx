/** A command to run in a terminal, or anything else to take along, with a button that copies it. */
import * as React from 'react'
import {
  CheckIcon,
  CopyIcon,
  LoaderCircleIcon,
  PlayIcon,
  SquareTerminalIcon,
} from 'lucide-react'
import { useTerminals } from '@/components/terminal/terminals'
import { Button } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { commandsIn } from '@/lib/commands'
import { useRunner } from '@/lib/use-runs'
import { errorWords } from '@/lib/words'
import type { KnownCommand } from '@/lib/commands'

/** A project's phlo is in its own environment, so a terminal finds it through uv. */
const runnable = (command: string) =>
  command.replace(/^phlo /gm, 'uv run phlo ')

/** Runs the command where the page or the lakehouse's computer can. */
function useRun(
  command: string,
  onRun: (() => void) | null | undefined,
  as: KnownCommand | undefined,
) {
  const runner = useRunner()
  const run = onRun === undefined ? runner(command, as) : onRun
  const [running, setRunning] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const start = async () => {
    setRunning(true)
    setError(null)
    try {
      await run?.()
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setRunning(false)
    }
  }
  return { shown: run !== null || onRun === null, run, running, error, start }
}

function RunButton({ run, running, start }: ReturnType<typeof useRun>) {
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={running ? 'Running' : 'Run it'}
      title="Run it on the lakehouse’s computer"
      disabled={!run || running}
      onClick={() => void start()}
    >
      {running ? (
        <LoaderCircleIcon className="size-3.5 animate-spin" />
      ) : (
        <PlayIcon className="size-3.5" />
      )}
    </Button>
  )
}

/** Types it in the terminal, where there is one. A line break would run it. */
function TypeButton({ command }: { command: string }) {
  const terminals = useTerminals()
  if (
    !terminals?.access?.on ||
    !terminals.access.helper_running ||
    command.includes('\n')
  )
    return null
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label="Type it in the terminal"
      title="Type it in the terminal. You press Enter."
      onClick={() => {
        terminals.setDocked(true)
        terminals.typeIn(command)
      }}
    >
      <SquareTerminalIcon className="size-3.5" />
    </Button>
  )
}

function CopyButton({ command, what }: { command: string; what: string }) {
  const [copied, setCopied] = React.useState(false)
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={copied ? 'Copied' : `Copy ${what}`}
      onClick={() =>
        void navigator.clipboard.writeText(command).then(
          () => {
            setCopied(true)
            window.setTimeout(() => setCopied(false), 2000)
          },
          // The browser can refuse. The command can still be selected.
          () => undefined,
        )
      }
    >
      {copied ? (
        <CheckIcon className="size-3.5" />
      ) : (
        <CopyIcon className="size-3.5" />
      )}
    </Button>
  )
}

/** The commands that some text names and that can run from here, each as a line of its own. */
export function CommandsIn({ text }: { text: string }) {
  const runner = useRunner()
  return commandsIn(text)
    .filter((command) => runner(command))
    .map((command) => <CommandLine key={command} command={command} />)
}

export function CommandLine({
  command: said,
  prompt = '$',
  what = 'the command',
  onRun,
  as,
}: {
  command: string
  /** What stands before it. Nothing for something that is not a command. */
  prompt?: string
  what?: string
  /**
   * The page's own way to run it, such as the button that does the same. Null while that
   * cannot be done. Without it, the lakehouse's computer runs the commands that it knows.
   */
  onRun?: (() => void) | null
  /** What runs it there, for a command that they do not all know. */
  as?: KnownCommand
}) {
  const command = prompt ? runnable(said) : said
  const run = useRun(said, onRun, as)
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex min-w-0 items-center gap-2 rounded-lg border border-border bg-sunken py-1.5 pr-1.5 pl-3 font-mono text-[12px]">
        {prompt ? (
          <span aria-hidden className="text-muted-foreground">
            {prompt}
          </span>
        ) : null}
        <code className="min-w-0 flex-1 leading-normal whitespace-pre-wrap [overflow-wrap:anywhere]">
          {command}
        </code>
        {prompt && run.shown ? <RunButton {...run} /> : null}
        {prompt ? <TypeButton command={command} /> : null}
        <CopyButton command={command} what={what} />
      </div>
      {run.error ? <Said tone="bad">{run.error}</Said> : null}
    </div>
  )
}
