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
import { useCapabilityPage } from '@/lib/capability-pages'
import { usePanes } from '@/lib/panes/context'
import { paneIds } from '@/lib/panes/tree'
import { useCommandPalette } from './command-palette'
import type { Panes } from '@/lib/panes/context'
import type { Env } from '@/lib/data/types'

const destinations = {
  h: { to: '/', label: 'Home' },
  t: { to: '/assets', label: 'Tables' },
  r: { to: '/runs', label: 'Runs' },
  l: { to: '/logs', label: 'Logs' },
  i: { to: '/incidents', label: 'Incidents' },
  j: { to: '/jobs', label: 'Jobs and schedules' },
  s: { to: '/settings', label: 'Settings' },
} as const
/** Only where a query engine answers. */
const query = { q: { to: '/query', label: 'Query' } } as const
/** Only where the tables have branches. */
const branches = { b: { to: '/branches', label: 'Branches' } } as const
/** Only where there is a model to ask. */
const ask = { a: { to: '/ask', label: 'Ask phlo, as a page' } } as const

/** Keys that someone types somewhere, or that belong to a longer shortcut. */
function isTyping(event: KeyboardEvent) {
  const { target } = event
  return (
    (target instanceof Element &&
      target.closest(
        'input, textarea, select, [contenteditable="true"], [role="textbox"]',
      ) !== null) ||
    event.metaKey ||
    event.ctrlKey ||
    event.altKey ||
    event.defaultPrevented
  )
}

/** What G and another key do with the pages that are beside each other. */
function inPanes(panes: Panes | null, key: string) {
  if (panes?.now.tree.type !== 'split') return false
  const { tree, focused, alone } = panes.now
  const id = /^[1-9]$/.test(key) ? paneIds(tree).at(Number(key) - 1) : undefined
  if (id !== undefined) panes.focus(id)
  else if (key === 'x') void panes.close(focused)
  else if (key === 'f') panes.setAlone(!alone)
  else return false
  return true
}

export function KeyboardShortcuts({ env }: { env: Env }) {
  const navigate = useNavigate()
  const { shows } = useAssistant()
  const hasQuery = Boolean(useCapabilityPage('query'))
  const hasBranches = Boolean(useCapabilityPage('branches'))
  const { askBeside } = useCommandPalette()
  const panes = usePanes()
  const places = React.useMemo(
    (): Record<string, { to: string; label: string }> => ({
      ...destinations,
      ...(hasQuery ? query : {}),
      ...(hasBranches ? branches : {}),
      ...(shows ? ask : {}),
    }),
    [shows, hasQuery, hasBranches],
  )
  const [open, setOpen] = React.useState(false)
  const [search, setSearch] = React.useState('')
  React.useEffect(() => {
    const besides = () => {
      if (!panes?.hasRoom) return false
      askBeside()
      return true
    }
    const goTo = (key: string) => {
      if (!Object.hasOwn(places, key)) return false
      const destination = places[key]
      void navigate({ to: destination.to, search: { env } })
      return true
    }
    let prefixAt = 0
    const onKey = (event: KeyboardEvent) => {
      if (isTyping(event)) {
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
      const afterG = prefixAt > 0 && Date.now() - prefixAt < 1200
      const done =
        key === '\\' ? besides() : afterG && (inPanes(panes, key) || goTo(key))
      if (done) event.preventDefault()
      prefixAt = !done && key === 'g' ? Date.now() : 0
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [env, navigate, open, panes, askBeside, places])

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
      name: 'Pages beside each other',
      items: [
        ['Open a page beside this one', '\\'],
        ['Open a link beside this page', '⌥ / Alt click'],
        ['Open a link below this page', '⌥ / Alt Shift click'],
        ['Go to one of them', 'G then 1 to 9'],
        ['Show this one alone, or all again', 'G then F'],
        ['Close this one', 'G then X'],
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
      name: 'On a line between two pages or two parts of a page',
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
