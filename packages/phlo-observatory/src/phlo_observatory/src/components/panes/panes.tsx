/** Keeps the pages that are open beside each other, each with a router and a history of its own. */
import * as React from 'react'
import {
  RouterContextProvider,
  createMemoryHistory,
  createRouter,
  useRouter,
  useRouterState,
} from '@tanstack/react-router'
import {
  MAIN,
  fits,
  keepArrangement,
  keptArrangement,
  movedPane,
  onePane,
  roomFor,
  withMain,
  withPane,
  withoutPane,
} from '@/lib/panes/arrangement'
import { PanesContext } from '@/lib/panes/context'
import { addPane, newName, paneIds } from '@/lib/panes/tree'
import type { Arrangement } from '@/lib/panes/arrangement'
import type { Size } from '@/lib/panes/geometry'
import type { Env } from '@/lib/data/types'
import type { AnyRouter, RouterHistory } from '@tanstack/react-router'
import type { Panes } from '@/lib/panes/context'

/** The chat as a whole page. The room for all panes is then its, so it is in none of them. */
const CHAT = '/ask'

/**
 * Pages that keep work which is not saved yet, or that share one thing. Two of the same would
 * write over each other, so there is only ever one, and a link to it goes there.
 */
const singles = [
  '/query',
  '/notebooks',
  '/terminal',
  '/settings',
  '/file-tables',
]
const onceOf = (path: string) =>
  path.startsWith('/settings/audit-log')
    ? undefined
    : singles.find((one) => path === one || path.startsWith(`${one}/`))

const pathOf = (href: string) => new URL(href, 'http://page.invalid').pathname

/** Whether a link only names a page that is there. It then stays at the part that is open. */
function isPlain(href: string, there: string) {
  const { pathname, searchParams } = new URL(href, 'http://page.invalid')
  searchParams.delete('env')
  return (
    href === there || (pathname === pathOf(there) && searchParams.size === 0)
  )
}

const envOf = (href: string) =>
  new URL(href, 'http://page.invalid').searchParams.get('env')

function inEnv(href: string, env: Env) {
  const url = new URL(href, 'http://page.invalid')
  url.searchParams.set('env', env)
  return `${url.pathname}${url.search}${url.hash}`
}

/** The same routes as the app, with addresses that only this pane knows. */
function newRouter(outer: AnyRouter, entries: Array<string>): AnyRouter {
  const router = createRouter({
    routeTree: outer.routeTree,
    history: createMemoryHistory({ initialEntries: entries }),
    defaultPreload: 'intent',
    defaultNotFoundComponent: outer.options.defaultNotFoundComponent,
    defaultErrorComponent: outer.options.defaultErrorComponent,
  })
  // Each new router takes itself for the only one. Calls to the server ask the app's own.
  window.__TSR_ROUTER__ = outer
  return router
}

/** The questions that pages ask before someone leaves them. The first is always ours. */
const questionsOf = ({ history }: { history: RouterHistory }, ours: unknown) =>
  history._getBlockers().filter((one) => one !== ours)

const wouldLose = (router: AnyRouter, ours: unknown) =>
  questionsOf(router, ours).some(({ enableBeforeUnload: asks = true }) =>
    typeof asks === 'function' ? asks() : asks,
  )

function useStage(stage: React.RefObject<HTMLDivElement | null>) {
  // Before anyone measured, there is room for the one page that is there.
  const [size, setSize] = React.useState<Size | null>(null)
  React.useLayoutEffect(() => {
    const element = stage.current
    if (!element || typeof ResizeObserver === 'undefined') return
    const measure = () =>
      setSize((before) => {
        const { clientWidth: width, clientHeight: height } = element
        // Hidden behind something that fills the window, it keeps the size that it had.
        if (!width || !height) return before
        return before?.width === width && before.height === height
          ? before
          : { width, height }
      })
    // It also says how large the room is to begin with.
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [stage])
  return size
}

type Guard = Parameters<RouterHistory['block']>[0]

export function PanesProvider({
  env,
  owner,
  children,
}: {
  env: Env
  /** Whose panes they are, and in which environment. */
  owner: string
  children: React.ReactNode
}) {
  const outer: AnyRouter = useRouter()
  const [now, setNow] = React.useState<Arrangement>(onePane)
  const latest = React.useRef(now)
  const routers = React.useRef(new Map<string, AnyRouter>())
  /** Every address in the history of a pane, as its router keeps them. */
  const entries = React.useRef(new Map<string, Array<string>>())
  const guards = React.useRef(new Map<string, Guard>())
  const stage = React.useRef<HTMLDivElement>(null)
  const size = useStage(stage)
  const room = React.useRef(size)
  room.current = size

  const change = React.useCallback(
    (next: (before: Arrangement) => Arrangement) => {
      latest.current = next(latest.current)
      setNow(latest.current)
      keepArrangement(owner, latest.current)
    },
    [owner],
  )
  const routerOf = React.useCallback(
    (id = latest.current.focused) => routers.current.get(id) ?? outer,
    [outer],
  )
  const hrefOf = React.useCallback(
    (id: string): string => routerOf(id).history.location.href,
    [routerOf],
  )
  const focus = React.useCallback(
    (id: string) => {
      if (latest.current.focused !== id)
        change((before) => ({ ...before, focused: id }))
    },
    [change],
  )
  /** For someone who uses the keyboard, and for what reads a page aloud. */
  const goTo = React.useCallback(
    (id: string) => {
      focus(id)
      requestAnimationFrame(() => {
        const pane = stage.current?.querySelector<HTMLElement>(
          `[data-pane="${id}"]`,
        )
        if (pane && !pane.contains(document.activeElement)) pane.focus()
      })
    },
    [focus],
  )

  /** The pane that has the page which there is only one of, other than this pane. */
  const elsewhere = React.useCallback(
    (href: string, but?: string) => {
      const once = onceOf(pathOf(href))
      return once
        ? paneIds(latest.current.tree).find(
            (id) => id !== but && onceOf(pathOf(hrefOf(id))) === once,
          )
        : undefined
    },
    [hrefOf],
  )

  /** Whether someone agrees to lose what is not saved in a pane. */
  const mayLeave = React.useCallback(
    async (id: string) => {
      const history: RouterHistory = routerOf(id).history
      const nextLocation = {
        ...history.location,
        href: '/',
        pathname: '/',
        search: '',
        hash: '',
      }
      for (const { blockerFn } of questionsOf(
        routerOf(id),
        guards.current.get(id),
      ))
        if (
          await blockerFn({
            currentLocation: history.location,
            nextLocation,
            action: 'PUSH',
          })
        )
          return false
      return true
    },
    [routerOf],
  )

  /** Sends what a pane can't show to where it can be shown. */
  const guard = React.useCallback(
    (id: string) => {
      const router = routerOf(id)
      const ours: Guard = {
        enableBeforeUnload: false,
        blockerFn: async ({ nextLocation: { href } }) => {
          const nextEnv = envOf(href)
          if (nextEnv && nextEnv !== env) {
            // Every pane shows the same environment, so the others close.
            if (id !== MAIN) {
              outer.history.push(href)
              return true
            }
            for (const other of routers.current.keys())
              if (!(await mayLeave(other))) return true
            return false
          }
          if (id !== MAIN && pathOf(href) === CHAT) {
            goTo(MAIN)
            outer.history.push(href)
            return true
          }
          const there = elsewhere(href, id)
          if (there === undefined) return false
          goTo(there)
          if (!isPlain(href, hrefOf(there))) routerOf(there).history.push(href)
          return true
        },
      }
      guards.current.set(id, ours)
      const release = router.history.block(ours)
      return () => {
        release()
        guards.current.delete(id)
      }
    },
    [env, outer, routerOf, mayLeave, elsewhere, goTo],
  )

  const releases = React.useRef(new Map<string, () => void>())
  const start = React.useCallback(
    (id: string, href: string) => {
      const visited = [href]
      const router = newRouter(outer, visited)
      entries.current.set(id, visited)
      routers.current.set(id, router)
      const release = guard(id)
      const unsubscribe = router.subscribe('onResolved', ({ toLocation }) =>
        change((before) =>
          id in before.hrefs
            ? {
                ...before,
                hrefs: { ...before.hrefs, [id]: toLocation.href },
              }
            : before,
        ),
      )
      releases.current.set(id, () => {
        release()
        unsubscribe()
        router.history.destroy()
      })
    },
    [outer, guard, change],
  )
  const stop = React.useCallback((id: string) => {
    releases.current.get(id)?.()
    releases.current.delete(id)
    routers.current.delete(id)
    entries.current.delete(id)
  }, [])

  // The menu beside the chat opens pages in its place.
  const onChat = useRouterState({
    router: outer,
    select: ({ location }) => location.pathname === CHAT,
  })
  const focused = onChat ? MAIN : now.focused
  React.useEffect(() => {
    if (onChat) focus(MAIN)
  }, [onChat, focus])

  const split = now.tree.type === 'split'
  // Before the effects of any page, so that a page is not asked about a link that leaves it be.
  React.useLayoutEffect(() => guard(MAIN), [guard])

  // What was open before this tab was loaded again.
  React.useEffect(() => {
    const kept = keptArrangement(owner)
    if (kept) {
      const seen = new Set([onceOf(pathOf(hrefOf(MAIN)))])
      seen.delete(undefined)
      let whole = kept
      for (const [id, href] of Object.entries(kept.hrefs)) {
        const once = onceOf(pathOf(href))
        if (once && seen.has(once)) {
          whole = withoutPane(whole, id)
          continue
        }
        seen.add(once)
        start(id, inEnv(href, env))
      }
      change(() => whole)
    }
    const running = releases.current
    return () => {
      for (const id of [...running.keys()]) stop(id)
    }
  }, [owner, env, start, stop, change, hrefOf])

  React.useEffect(() => {
    if (!split) return
    // The browser only asks for the main pane by itself.
    const ask = (event: BeforeUnloadEvent) => {
      for (const [id, router] of routers.current)
        if (wouldLose(router, guards.current.get(id))) event.preventDefault()
    }
    window.addEventListener('beforeunload', ask)
    return () => window.removeEventListener('beforeunload', ask)
  }, [split])

  const pageAt = React.useCallback(
    (href: string) => {
      const here = window.location.origin
      if (!URL.canParse(href, here)) return null
      const url = new URL(href, here)
      if (url.origin !== here) return null
      const [, , route] = outer.getMatchedRoutes(url.pathname)
      return route?.id.startsWith('/_app/') && url.pathname !== CHAT
        ? `${url.pathname}${url.search}${url.hash}`
        : null
    },
    [outer],
  )

  const openBeside = React.useCallback<Panes['openBeside']>(
    (asked, { place, quietly } = {}) => {
      const href = inEnv(asked, env)
      const go = quietly ? focus : goTo
      // The chat as a page takes the place of all panes, and any page takes its place.
      if ([hrefOf(MAIN), href].some((one) => pathOf(one) === CHAT)) {
        go(MAIN)
        outer.history.push(href)
        return true
      }
      const there =
        elsewhere(href) ??
        (place
          ? undefined
          : paneIds(latest.current.tree).find(
              (id) => inEnv(hrefOf(id), env) === href,
            ))
      if (there !== undefined) {
        go(there)
        if (!isPlain(href, hrefOf(there))) routerOf(there).history.push(href)
        return true
      }
      const { tree } = latest.current
      const holds =
        place &&
        room.current &&
        fits(addPane(tree, place.beside, 'new', place.direction), room.current)
      const to = holds
        ? place
        : room.current && roomFor(latest.current, room.current)
      if (!to) {
        if (!quietly) window.open(href, '_blank', 'noopener')
        return false
      }
      const id = newName()
      start(id, href)
      change((before) => withPane(before, id, href, to))
      go(id)
      return true
    },
    [env, outer, focus, goTo, elsewhere, hrefOf, routerOf, start, change],
  )

  const back = React.useCallback(
    async (id: string) => {
      const { history } = routerOf(id)
      const { __TSR_index: at } = history.location.state
      const before = at ? entries.current.get(id)?.[at - 1] : undefined
      // The browser's own history asks by itself, and one in memory does not.
      if (id !== MAIN) {
        const there = before === undefined ? undefined : elsewhere(before, id)
        if (there !== undefined) return goTo(there)
        if (!(await mayLeave(id))) return
      }
      history.back()
    },
    [routerOf, elsewhere, goTo, mayLeave],
  )

  const close = React.useCallback(
    async (id: string) => {
      if (!(await mayLeave(id))) return
      if (id !== MAIN) {
        change((before) => withoutPane(before, id))
        stop(id)
        goTo(latest.current.focused)
        return
      }
      // The page of another pane takes its place, and starts again there.
      const others = paneIds(latest.current.tree).filter((one) => one !== MAIN)
      const from =
        others.find(
          (one) => !wouldLose(routerOf(one), guards.current.get(one)),
        ) ?? others.at(0)
      if (from === undefined || !(await mayLeave(from))) return
      const href = hrefOf(from)
      change((before) => withMain(before, from))
      stop(from)
      outer.history.push(href, undefined, { ignoreBlocker: true })
      goTo(latest.current.focused)
    },
    [change, stop, goTo, mayLeave, routerOf, hrefOf, outer],
  )

  const refresh = React.useCallback(async () => {
    await Promise.all(
      [outer, ...routers.current.values()].map((router) => router.invalidate()),
    )
  }, [outer])

  const hasRoom = size !== null && roomFor(now, size) !== null
  const crowded = split && size !== null && !fits(now.tree, size)
  const panes = React.useMemo<Panes>(
    () => ({
      now,
      routerOf,
      hasRoom,
      crowded,
      pageAt,
      openBeside,
      back,
      close,
      focus: goTo,
      setAlone: (alone) => change((before) => ({ ...before, alone })),
      move: (id, place) => {
        change((before) => movedPane(before, id, place))
        goTo(id)
      },
      change,
      refresh,
      stage,
      size,
    }),
    [
      now,
      routerOf,
      hasRoom,
      crowded,
      pageAt,
      openBeside,
      back,
      close,
      goTo,
      change,
      refresh,
      size,
    ],
  )
  return (
    <PanesContext value={panes}>
      <AboutFocused outer={outer} focused={routerOf(focused)}>
        {children}
      </AboutFocused>
    </PanesContext>
  )
}

/**
 * The menu, the search and the chat are about the page that someone works in, and go on from
 * there. The main pane gets its own router back in the stage.
 */
function AboutFocused({
  outer,
  focused,
  children,
}: {
  outer: AnyRouter
  focused: AnyRouter
  children: React.ReactNode
}) {
  // A page that is still being read for the first time knows nothing about itself.
  const known = useRouterState({
    router: focused,
    select: ({ matches }) =>
      matches.some(
        ({ routeId, status }) => routeId === '/_app' && status === 'success',
      ),
  })
  return (
    <RouterContextProvider router={known ? focused : outer}>
      {children}
    </RouterContextProvider>
  )
}
