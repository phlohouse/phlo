/** The terminals below whichever page is open, so that someone can work beside it. */
import { Link, useRouterState } from '@tanstack/react-router'
import { Maximize2Icon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { ResizeLine } from '@/components/ui/resize'
import { sized } from '@/lib/sizes'
import { useTerminals } from './terminals'
import { TerminalWindow } from './window'

export function TerminalDock({ env }: { env: string }) {
  const terminals = useTerminals()
  const onItsPage = useRouterState({
    select: ({ location }) => location.pathname === '/terminal',
  })
  if (!terminals?.docked || onItsPage) return null
  return (
    <>
      <ResizeLine
        name="terminal"
        label="Height of the terminal"
        sizes="after"
        up
        className="block translate-y-[0.5px]"
      />
      <div
        className="flex h-(--sized) shrink-0 border-t border-line"
        style={sized('terminal', {
          least: '120px',
          usual: 'min(340px, 50%)',
          most: '80%',
        })}
      >
        <TerminalWindow
          actions={
            <>
              <Button
                variant="ghost"
                size="icon-sm"
                nativeButton={false}
                aria-label="Open the terminal as a page"
                render={<Link to="/terminal" search={{ env }} />}
              >
                <Maximize2Icon className="size-3.5" />
              </Button>
              <Button
                variant="ghost"
                size="icon-sm"
                aria-label="Hide the terminal"
                title="Hide it. What runs in it goes on."
                onClick={() => terminals.setDocked(false)}
              >
                <XIcon className="size-3.5" />
              </Button>
            </>
          }
        />
      </div>
    </>
  )
}
