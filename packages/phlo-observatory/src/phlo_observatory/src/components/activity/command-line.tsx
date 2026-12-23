/** A command to run in a terminal, with a button that copies it. */
import * as React from 'react'
import { CheckIcon, CopyIcon } from 'lucide-react'

export function CommandLine({ command }: { command: string }) {
  const [copied, setCopied] = React.useState(false)
  return (
    <div className="flex min-w-0 items-center gap-2 rounded-lg border border-border bg-sunken py-1.5 pr-1.5 pl-3 font-mono text-[12px]">
      <span aria-hidden className="text-muted-foreground">
        $
      </span>
      <code className="min-w-0 flex-1 overflow-x-auto whitespace-nowrap">
        {command}
      </code>
      <button
        type="button"
        aria-label={copied ? 'Copied' : 'Copy the command'}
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
        className="inline-flex size-7 shrink-0 cursor-pointer items-center justify-center rounded-md text-muted-foreground hover:bg-soft hover:text-foreground"
      >
        {copied ? (
          <CheckIcon className="size-3.5" />
        ) : (
          <CopyIcon className="size-3.5" />
        )}
      </button>
    </div>
  )
}
