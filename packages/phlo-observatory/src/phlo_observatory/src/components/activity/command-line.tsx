/** A command to run in a terminal, or anything else to take along, with a button that copies it. */
import * as React from 'react'
import { CheckIcon, CopyIcon, SquareTerminalIcon } from 'lucide-react'
import { useTerminals } from '@/components/terminal/terminals'
import { Button } from '@/components/ui/button'

/** A project's phlo is in its own environment, so a terminal finds it through uv. */
const runnable = (command: string) =>
  command.replace(/^phlo /gm, 'uv run phlo ')

export function CommandLine({
  command: said,
  prompt = '$',
  what = 'the command',
}: {
  command: string
  /** What stands before it. Nothing for something that is not a command. */
  prompt?: string
  what?: string
}) {
  const command = prompt ? runnable(said) : said
  const [copied, setCopied] = React.useState(false)
  const terminals = useTerminals()
  // A line break would run it, and running it is up to them.
  const canType =
    Boolean(prompt) &&
    Boolean(terminals?.access?.on && terminals.access.helper_running) &&
    !command.includes('\n')
  return (
    <div className="flex min-w-0 items-center gap-2 rounded-lg border border-border bg-sunken py-1.5 pr-1.5 pl-3 font-mono text-[12px]">
      {prompt ? (
        <span aria-hidden className="text-muted-foreground">
          {prompt}
        </span>
      ) : null}
      <code className="min-w-0 flex-1 leading-normal whitespace-pre-wrap [overflow-wrap:anywhere]">
        {command}
      </code>
      {canType ? (
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Type it in the terminal"
          title="Type it in the terminal. You press Enter."
          onClick={() => {
            terminals?.setDocked(true)
            terminals?.typeIn(command)
          }}
        >
          <SquareTerminalIcon className="size-3.5" />
        </Button>
      ) : null}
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
    </div>
  )
}
