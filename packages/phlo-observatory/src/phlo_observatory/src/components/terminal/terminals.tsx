/** The terminals someone has open. They stay open while they go from page to page. */
import * as React from 'react'
import { closeTerminal, openTerminal } from '@/lib/terminal-line'
import { getTerminals } from '@/lib/data/api/terminals'
import { errorWords } from '@/lib/words'
import type { Terminals } from '@/lib/data/api/terminals'
import type { Typist } from './screen'

/** `ended` says why, where its shell did not end by itself. */
export type Tab = { id: string; name: string; ended?: string }
// The shell hears the real size as soon as there is a screen.
const FIRST_SIZE = { columns: 120, rows: 30 }

type Shared = {
  /** What the API says about terminals: null for someone who may have none. */
  access: Terminals | null | undefined
  /** Why nobody could say whether there are terminals. */
  unknown: string | null
  look: () => Promise<void>
  tabs: Array<Tab>
  active: Tab | undefined
  opening: boolean
  error: string | null
  setError: (error: string | null) => void
  pick: (id: string) => void
  open: () => Promise<void>
  close: (id: string) => void
  ended: (id: string, reason: string | null) => void
  /** Passes text to the active terminal, or to a new one. */
  typeIn: (text: string) => void
  setTypist: (typist: Typist | null) => void
  docked: boolean
  setDocked: (docked: boolean) => void
}

const Context = React.createContext<Shared | null>(null)

/** Null outside the app's shell. */
export const useTerminals = () => React.useContext(Context)

function useTabs() {
  const [tabs, setTabs] = React.useState<Array<Tab>>([])
  const [picked, setPicked] = React.useState<string>()
  const add = React.useCallback(
    (ids: Array<string>) =>
      setTabs((before) => {
        const known = new Set(before.map(({ id }) => id))
        const last = Number(before.at(-1)?.name.split(' ').at(-1) ?? 0)
        return [
          ...before,
          ...ids
            .filter((id) => !known.has(id))
            .map((id, index) => ({
              id,
              name: `Terminal ${last + index + 1}`,
            })),
        ]
      }),
    [],
  )
  const remove = (gone: string) =>
    setTabs((before) => before.filter(({ id }) => id !== gone))
  return {
    tabs,
    active: tabs.find(({ id }) => id === picked) ?? tabs.at(-1),
    pick: setPicked,
    add,
    remove,
    // As any terminal window: `exit` closes it. Anything else stays, to be read.
    ended: (id: string, reason: string | null) =>
      reason === null
        ? remove(id)
        : setTabs((before) =>
            before.map((tab) =>
              tab.id === id ? { ...tab, ended: reason } : tab,
            ),
          ),
  }
}

export function TerminalsProvider({
  role = null,
  children,
}: {
  /** The role someone works in. Another one may or may not have terminals. */
  role?: string | null
  children: React.ReactNode
}) {
  const { tabs, active, pick, add, remove, ended } = useTabs()
  const [access, setAccess] = React.useState<Terminals | null>()
  const [unknown, setUnknown] = React.useState<string | null>(null)
  const [opening, setOpening] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [docked, setDocked] = React.useState(false)
  const typist = React.useRef<Typist | null>(null)
  const waiting = React.useRef('')

  const look = React.useCallback(async () => {
    try {
      const found = await getTerminals()
      setAccess(found)
      setUnknown(null)
      if (found?.on) add(found.items.map(({ id }) => id))
    } catch (reason) {
      // No terminal is no reason to disturb any other page. Its own page says why.
      setAccess(null)
      setUnknown(errorWords(reason))
    }
  }, [add])
  React.useEffect(() => void look(), [look, role])

  const open = async () => {
    setOpening(true)
    setError(null)
    try {
      const { id } = await openTerminal(FIRST_SIZE)
      add([id])
      pick(id)
    } catch (reason) {
      waiting.current = ''
      setError(errorWords(reason))
    } finally {
      setOpening(false)
    }
  }

  // A panel without a terminal in it is only in the way.
  const hideAfterLast = () => {
    if (tabs.length <= 1) setDocked(false)
  }

  const shared: Shared = {
    access,
    unknown,
    look,
    tabs,
    active,
    opening,
    error,
    setError,
    pick,
    open,
    close: (id) => {
      remove(id)
      // One that was too many may be the one that is gone now.
      setError(null)
      hideAfterLast()
      void closeTerminal(id).catch(() => undefined)
    },
    ended: (id, reason) => {
      ended(id, reason)
      setError(null)
      if (reason === null) hideAfterLast()
    },
    typeIn: (text) => {
      if (typist.current && active && !active.ended) return typist.current(text)
      waiting.current += text
      if (!opening && (!active || active.ended)) void open()
    },
    setTypist: (next) => {
      typist.current = next
      if (!next || !waiting.current) return
      next(waiting.current)
      waiting.current = ''
    },
    docked,
    setDocked,
  }
  return <Context.Provider value={shared}>{children}</Context.Provider>
}
