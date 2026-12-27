/** What a page and the menu know about the panes around them. */
import * as React from 'react'
import { useRouter, useRouterState } from '@tanstack/react-router'
import { MAIN, onePane } from './arrangement'
import { paneIds } from './tree'
import type { AnyRouter } from '@tanstack/react-router'
import type { Arrangement, Place } from './arrangement'
import type { Size } from './geometry'

export type OpenBeside = {
  /** Where it goes. Without one, it goes where there is room. */
  place?: Place
  /** Leaves what someone is typing in alone, and opens no other browser tab. */
  quietly?: boolean
}

export type Panes = {
  now: Arrangement
  /** The router of a pane, or of the one that someone works in. */
  routerOf: (id?: string) => AnyRouter
  /** There is room for one more. */
  hasRoom: boolean
  /** The room is too small for all of them, so it shows one at a time. */
  crowded: boolean
  /** Whether an address is a page that can be in a pane. Gives it as a path, or null. */
  pageAt: (href: string) => string | null
  /** Opens a page beside the others, or goes to it where it is open. Without room it gets a
   *  browser tab, or gives false when it was to be quiet. */
  openBeside: (href: string, how?: OpenBeside) => boolean
  /** Goes back in a pane, unless someone wants to keep what is not saved in it. */
  back: (id: string) => Promise<void>
  /** Closes a pane, unless someone wants to keep what is not saved in it. */
  close: (id: string) => Promise<void>
  focus: (id: string) => void
  setAlone: (alone: boolean) => void
  move: (id: string, place: Place) => void
  change: (next: (now: Arrangement) => Arrangement) => void
  /** Reads the page in every pane again. */
  refresh: () => Promise<void>
  stage: React.RefObject<HTMLDivElement | null>
  /** How large the room for all of them is, once it was measured. */
  size: Size | null
}

export const PanesContext = React.createContext<Panes | null>(null)
export const usePanes = () => React.useContext(PanesContext)

/** The pane that a page is in. A page outside of any pane is always in sight. */
export const PaneContext = React.createContext<{
  id: string
  inSight: boolean
  /** It has no room for two parts beside each other. */
  narrow: boolean
} | null>(null)
export const usePane = () => React.useContext(PaneContext)

/** Reads every page that is open again, after something that all of them may show. */
export function useReadAgain() {
  const router = useRouter()
  const refresh = usePanes()?.refresh
  return React.useCallback(
    async () => (refresh ? refresh() : router.invalidate()),
    [refresh, router],
  )
}

/** Whether someone works in this page now, for a key that only one page may answer. */
export function useIsFocused() {
  const pane = usePane()
  const panes = usePanes()
  return !pane || !panes || panes.now.focused === pane.id
}

/** The router of the browser's address, also for what is about a page beside it. */
export function useMainRouter(): AnyRouter {
  const router = useRouter()
  return usePanes()?.routerOf(MAIN) ?? router
}

/** The path of every page that is open. The one that someone works in comes first. */
export function useOpenPaths(): Array<string> {
  const panes = usePanes()
  const main = useRouterState({
    router: useMainRouter(),
    select: ({ location }): string => location.href,
  })
  const { now } = panes ?? { now: onePane }
  return paneIds(now.tree)
    .toSorted((a, b) => Number(b === now.focused) - Number(a === now.focused))
    .map((id) => now.hrefs[id] ?? main)
}

const lastTitle = (matches: ReadonlyArray<{ meta?: unknown }>) =>
  matches
    .flatMap(({ meta }) =>
      Array.isArray(meta) ? (meta as Array<unknown>) : [],
    )
    .flatMap((one) =>
      one &&
      typeof one === 'object' &&
      'title' in one &&
      typeof one.title === 'string'
        ? [one.title]
        : [],
    )
    .at(-1)

/** The name of the page that is open, as a browser tab shows it. */
export const titleOf = (matches: ReadonlyArray<{ meta?: unknown }>) =>
  lastTitle(matches)?.replace(/ · phlo$/, '') ?? 'Loading'

export function usePaneTitle(id: string) {
  const router = usePanes()?.routerOf(id)
  return useRouterState({
    router,
    select: ({ matches }) => titleOf(matches),
  })
}
