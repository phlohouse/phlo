/** Lists implemented shortcuts and handles two-key navigation outside editors. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { KeyboardIcon } from 'lucide-react'
import { useAssistant } from '@/components/ask/assistant'
import { Input } from '@/components/ui/input'
import { Kbd } from '@/components/ui/separator'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Heading } from '@/components/ui/heading'
import { Button } from '@/components/ui/button'
import type { Env } from '@/lib/data/types'

const destinations = {
  h: { to: '/', label: 'Home' },
  t: { to: '/assets', label: 'Tables' },
  q: { to: '/query', label: 'Query' },
  r: { to: '/runs', label: 'Runs' },
  l: { to: '/logs', label: 'Logs' },
  i: { to: '/incidents', label: 'Incidents' },
  j: { to: '/pipelines', label: 'Jobs and schedules' },
  b: { to: '/branches', label: 'Branches' },
  s: { to: '/settings', label: 'Settings' },
} as const
/** Only where there is a model to ask. */
const ask = { a: { to: '/ask', label: 'Ask phlo, as a page' } } as const

export function KeyboardShortcuts({ env }: { env: Env }) {
  const navigate = useNavigate()
  const { shows } = useAssistant()
  const places = React.useMemo(
    () => (shows ? { ...destinations, ...ask } : destinations),
    [shows],
  )
  const [open, setOpen] = React.useState(false)
  const [search, setSearch] = React.useState('')
  React.useEffect(() => {
    let prefixAt = 0
    const onKey = (event: KeyboardEvent) => {
      const target = event.target
      const editing =
        target instanceof HTMLElement &&
        !!target.closest(
          'input, textarea, select, [contenteditable="true"], [role="textbox"]',
        )
      if (
        editing ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey ||
        event.defaultPrevented
      ) {
        prefixAt = 0
        return
      }
      if (event.key === '?' && !document.querySelector('[role="dialog"]')) {
        event.preventDefault()
        setOpen(true)
        prefixAt = 0
        return
      }
      if (open || document.querySelector('[role="dialog"]')) return
      const key = event.key.toLowerCase()
      const destination = places[key as keyof typeof places]
      if (prefixAt && Date.now() - prefixAt < 1200 && destination) {
        event.preventDefault()
        prefixAt = 0
        void navigate({ to: destination.to, search: { env } })
      } else {
        prefixAt = key === 'g' ? Date.now() : 0
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [env, navigate, open, places])

  const groups = [
    {
      name: 'Everywhere',
      items: [
        ['Search or do', '⌘ / Ctrl K'],
        ...(shows ? [['Ask phlo', '⌘ / Ctrl J'] as const] : []),
        ['Show keyboard shortcuts', '?'],
        ...Object.entries(places).map(([key, value]) => [
          `Go to ${value.label}`,
          `G then ${key.toUpperCase()}`,
        ]),
      ],
    },
    {
      name: 'Query editor',
      items: [
        ['Run current query', '⌘ / Ctrl Enter'],
        ['Undo', '⌘ / Ctrl Z'],
        ['Accept completion', 'Enter'],
      ],
    },
    {
      name: 'On a line between two parts of a page',
      items: [
        ['Move it', 'Arrow keys'],
        ['Move it further', 'Shift + arrow keys'],
        ['As small or as large as it goes', 'Home / End'],
        ['Back to the usual size', 'Enter'],
      ],
    },
  ]
  return (
    <>
      <Button
        variant="ghost"
        size="icon"
        onClick={() => setOpen(true)}
        aria-label="Keyboard shortcuts"
        title="Keyboard shortcuts (?)"
      >
        <KeyboardIcon className="size-4" />
      </Button>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next)
          if (!next) setSearch('')
        }}
      >
        <DialogContent className="max-w-[760px]">
          <DialogHeader className="flex-row items-center justify-between gap-4">
            <DialogTitle className="text-[13px] font-medium">
              Keyboard shortcuts
            </DialogTitle>
            <Input
              aria-label="Search shortcuts"
              placeholder="Search shortcuts"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              className="max-w-64"
            />
          </DialogHeader>
          <DialogBody className="grid gap-8 sm:grid-cols-2">
            {groups.map((group) => (
              <section key={group.name}>
                <Heading level={2} size="label" className="mb-2">
                  {group.name}
                </Heading>
                <ul className="m-0 list-none p-0">
                  {group.items
                    .filter(([label]) =>
                      label.toLowerCase().includes(search.toLowerCase()),
                    )
                    .map(([label, keys]) => (
                      <li
                        key={label}
                        className="flex items-center justify-between gap-4 border-b border-line py-2 text-[13px]"
                      >
                        {label}

                        <Kbd>{keys}</Kbd>
                      </li>
                    ))}
                </ul>
              </section>
            ))}
          </DialogBody>
          <DialogFooter className="justify-between text-xs text-muted-foreground">
            <span>
              Navigation shortcuts are inactive while typing. Ctrl replaces ⌘ on
              Windows and Linux.
            </span>
            <span className="shrink-0">
              <Kbd>esc</Kbd> Close
            </span>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}
