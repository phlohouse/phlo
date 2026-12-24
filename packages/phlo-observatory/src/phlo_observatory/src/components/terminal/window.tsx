/** The open terminals with a tab each. It fills a page, or sits below one. */
import * as React from 'react'
import { PlusIcon, SquareTerminalIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Notice, Said } from '@/components/ui/notice'
import { ListPad } from '@/components/ui/split'
import { Screen } from './screen'
import { useTerminals } from './terminals'

export function TerminalWindow({ actions }: { actions?: React.ReactNode }) {
  const terminals = useTerminals()
  const [down, setDown] = React.useState<string | null>(null)
  if (!terminals) return null
  const { tabs, active, opening, error, pick, open, close } = terminals
  return (
    <section
      aria-label="Terminals"
      className="flex min-h-0 min-w-0 flex-1 flex-col"
    >
      <div className="flex min-h-9 shrink-0 items-center gap-1 overflow-x-auto border-b border-line px-2">
        {tabs.map((tab) => (
          <span key={tab.id} className="flex shrink-0 items-center">
            <Button
              variant={tab === active ? 'secondary' : 'ghost'}
              size="sm"
              aria-pressed={tab === active}
              onClick={() => pick(tab.id)}
            >
              <SquareTerminalIcon className="size-3.5" />
              {tab.ended ? `${tab.name}, ended` : tab.name}
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Close ${tab.name}`}
              title="Close it, and end what runs in it"
              onClick={() => close(tab.id)}
            >
              <XIcon className="size-3.5" />
            </Button>
          </span>
        ))}
        <Button
          variant="ghost"
          size="sm"
          disabled={opening}
          onClick={() => void open()}
        >
          <PlusIcon className="size-3.5" />
          New terminal
        </Button>
        {actions ? (
          <span className="ml-auto flex shrink-0 gap-1">{actions}</span>
        ) : null}
      </div>
      {error ? (
        <Notice tone="bad" strip>
          {error}
        </Notice>
      ) : null}
      {active?.ended ? (
        <Notice tone="info" strip>
          This terminal has ended. {active.ended}
        </Notice>
      ) : down && active ? (
        <Notice tone="warn" strip>
          {down}
        </Notice>
      ) : null}
      {active ? (
        <Screen
          key={active.id}
          id={active.id}
          name={active.name}
          onReady={terminals.setTypist}
          onUp={() => setDown(null)}
          onDown={(reason) =>
            setDown(
              reason ??
                'The line to the lakehouse’s computer is down. phlo keeps trying.',
            )
          }
          onEnded={(reason) => terminals.ended(active.id, reason)}
          onFailed={() =>
            terminals.setError('This browser could not draw the terminal.')
          }
        />
      ) : (
        <ListPad>
          <Said>
            {opening ? 'Opening a terminal.' : 'No terminal is open.'}
          </Said>
        </ListPad>
      )}
    </section>
  )
}
