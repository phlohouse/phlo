/** The pages that an answer opens, or has a button for. */
import * as React from 'react'
import {
  Link,
  linkOptions,
  useNavigate,
  useRouter,
  useRouterState,
} from '@tanstack/react-router'
import { ArrowRightIcon } from 'lucide-react'
import { useAssistant } from '@/components/ask/assistant'
import { buttonVariants } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { usePanes } from '@/lib/panes/context'
import type { ShownPage } from '@/lib/data/api/assistant'
import type { Env } from '@/lib/data/types'

const whole = {
  home: '/',
  requests: '/requests',
  tables: '/assets',
  sources: '/sources',
  data_products: '/data-products',
  metrics: '/metrics',
  reports: '/reports',
  map: '/map',
  connect: '/connect',
  query: '/query',
  notebooks: '/notebooks',
  models: '/models',
  changes: '/changes',
  branches: '/branches',
  terminal: '/terminal',
  runs: '/runs',
  checked_first: '/checked-first',
  incidents: '/incidents',
  jobs: '/jobs',
  logs: '/logs',
  services: '/services',
  system_health: '/system-health',
  tools: '/tools',
  upgrades: '/upgrades',
  backups: '/backups',
  storage: '/storage',
  people: '/people',
  personal_data: '/personal-data',
  passwords: '/passwords',
  audit_log: '/settings/audit-log',
  settings: '/settings',
} as const satisfies Record<ShownPage['page'], string>

/** What the address says besides the page. A page passes over what it does not know. */
type Look = { env: Env }

/** The pages that open at one thing, such as a table. */
const at = {
  tables: (of: string, search: Look) =>
    linkOptions({ to: '/assets/$assetId', params: { assetId: of }, search }),
  models: (of: string, search: Look) =>
    linkOptions({ to: '/models', search: { ...search, model: of } }),
  map: (of: string, search: Look) =>
    linkOptions({ to: '/map', search: { ...search, table: of } }),
  notebooks: (of: string, search: Look) =>
    linkOptions({ to: '/notebooks', search: { ...search, path: of } }),
  reports: (of: string, search: Look) =>
    linkOptions({ to: '/reports/$name', params: { name: of }, search }),
  runs: (of: string, search: Look) =>
    linkOptions({ to: '/runs/$runId', params: { runId: of }, search }),
  changes: (of: string, search: Look) =>
    linkOptions({ to: '/changes/$changeId', params: { changeId: of }, search }),
  incidents: (of: string, search: Look) =>
    linkOptions({
      to: '/incidents/$incidentId',
      params: { incidentId: of },
      search,
    }),
  jobs: (of: string, search: Look) =>
    linkOptions({ to: '/jobs/$jobName', params: { jobName: of }, search }),
}
const opensAtOne = (page: string): page is keyof typeof at => page in at

const linkTo = ({ page, of, show }: ShownPage, env: Env) => {
  const search = { ...show, env }
  return of && opensAtOne(page)
    ? at[page](of, search)
    : linkOptions({ to: whole[page], search })
}

/** Below this width the chat lies over the whole page, which nobody would then see. */
const coversThePage = () => !window.matchMedia('(min-width: 64rem)').matches

/** These keep what someone typed when they are left. */
const keeping = ['/ask', '/query', '/terminal']

/** Whether something was typed on this page, which leaving it could lose. */
function useTyped(path: string) {
  const typed = React.useRef<string | null>(null)
  const now = React.useRef(path)
  now.current = path
  React.useEffect(() => {
    const onInput = ({ target }: Event) => {
      if (
        target instanceof Element &&
        target.closest('#main-content, [role="dialog"]') &&
        !target.matches('[type="search"]') &&
        !keeping.includes(now.current)
      )
        typed.current = now.current
    }
    document.addEventListener('input', onInput, true)
    return () => document.removeEventListener('input', onInput, true)
  }, [])
  React.useEffect(() => {
    // Someone who left and came back finds the page as new.
    typed.current = null
  }, [path])
  return () =>
    typed.current === now.current ||
    document.querySelector('[role="dialog"], [role="alertdialog"]') !== null
}

/** Waits until the browser has laid out what just changed. */
const drawn = () =>
  new Promise((resolve) =>
    requestAnimationFrame(() => requestAnimationFrame(resolve)),
  )

/** Why a page that someone asked for did not open. */
export type Kept = 'typed' | 'no room'

/**
 * Opens the pages that an answer ends with, unless that would get in the way. `begin` notes
 * where someone is when they ask, and `end` says why one of them did not open.
 */
export function usePageOpener(env: Env) {
  const navigate = useNavigate()
  const router = useRouter()
  const panes = usePanes()
  const { setOpen } = useAssistant()
  const path = useRouterState({ select: (state) => state.location.pathname })
  const typed = useTyped(path)
  const now = React.useRef(path)
  now.current = path
  const from = React.useRef(path)
  // What it knew of the panes when the question was asked is old by the time of the answer.
  const latest = React.useRef(panes)
  latest.current = panes
  const beside = (page: ShownPage) =>
    latest.current?.openBeside(router.buildLocation(linkTo(page, env)).href, {
      quietly: true,
    }) ?? false
  /** Opens these beside the others, and says whether there was room for them all. */
  const openAll = (pages: Array<ShownPage>, stay: boolean) => {
    const was = latest.current?.now.focused
    const all = pages.map(beside).every(Boolean)
    // With several of them, people go on from where they were.
    if (was !== undefined && (stay || pages.length > 1))
      latest.current?.change((one) => ({ ...one, focused: was }))
    return all
  }
  return {
    begin: () => {
      from.current = now.current
    },
    end: async (pages: Array<ShownPage>): Promise<Kept | null> => {
      const asked = pages.filter((one) => one.now)
      // Whoever went elsewhere meanwhile is busy there.
      if (!asked.length || from.current !== now.current) return null
      // Beside the chat as a whole page nothing can be seen, so the first one takes its place.
      const full = now.current === '/ask'
      const here =
        asked.find((one) => !one.beside) ?? (full ? asked.at(0) : undefined)
      // What someone typed stays, and the page that they asked for opens next to it.
      const stays = here !== undefined && typed()
      if (stays && !beside(here)) return 'typed'
      if (coversThePage()) setOpen(false)
      const others = asked.filter((one) => one !== here)
      if (here && !stays) {
        const going = navigate(linkTo(here, env))
        // The room for the others is only known once the chat has made way.
        if (full && others.length) {
          await going
          await drawn()
        }
      }
      return openAll(others, here !== undefined) ? null : 'no room'
    },
  }
}

export function PageButtons({
  env,
  pages,
  kept,
}: {
  env: Env
  pages: Array<ShownPage>
  /** What kept one of them from opening by itself. */
  kept: Kept | null
}) {
  const { setOpen } = useAssistant()
  if (!pages.length) return null
  return (
    <div className="flex flex-col items-start gap-1.5">
      {kept ? (
        <Said>
          {kept === 'typed'
            ? 'There is something on this page that you may not have saved, so it stayed open.'
            : 'There is no room for all of them beside each other. Open the others from here.'}
        </Said>
      ) : null}
      {pages.map((page) => (
        <Link
          key={JSON.stringify([page.page, page.of, page.show])}
          {...linkTo(page, env)}
          className={buttonVariants({
            size: 'sm',
            variant: 'outline',
            className: 'max-w-full',
          })}
          onClick={() => {
            if (coversThePage()) setOpen(false)
          }}
        >
          <span className="truncate">Open {page.title}</span>
          <ArrowRightIcon aria-hidden />
        </Link>
      ))}
    </div>
  )
}
