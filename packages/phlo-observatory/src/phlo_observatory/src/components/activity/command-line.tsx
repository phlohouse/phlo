/** A command to run in a terminal, with a button that copies it. */
import * as React from 'react'
import { CheckIcon, CopyIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'

export function CommandLine({ command }: { command: string }) {
  const [copied, setCopied] = React.useState(false)
  return (
    <div className="flex min-w-0 items-center gap-2 rounded-lg border border-border bg-sunken py-1.5 pr-1.5 pl-3 font-mono text-[12px]">
      <span aria-hidden className="text-muted-foreground">
        $
      </span>
      <code className="min-w-0 flex-1 leading-normal [overflow-wrap:anywhere]">
        {command}
      </code>
      <Button
        variant="ghost"
        size="icon-sm"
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
