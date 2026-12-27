/** The pages that an answer opens, or has a button for. */
import * as React from 'react'
import {
  Link,
  linkOptions,
  useNavigate,
  useRouterState,
} from '@tanstack/react-router'
import { ArrowRightIcon } from 'lucide-react'
import { useAssistant } from '@/components/ask/assistant'
import { buttonVariants } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import type { ShownPage } from '@/lib/data/api/assistant'
import type { Env } from '@/lib/data/types'

const whole = {
  home: '/',
  requests: '/requests',
  tables: '/assets',
  sources: '/sources',
  data_products: '/data-products',
  metrics: '/metrics',
  map: '/map',
  connect: '/connect',
  query: '/query',
  notebooks: '/notebooks',
  models: '/models',
  changes: '/changes',
  branches: '/branches',
  terminal: '/terminal',
  runs: '/runs',
  incidents: '/incidents',
  jobs: '/pipelines',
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

/** The pages that open at one thing, such as a table. */
const at = {
  tables: (of: string, env: Env) =>
    linkOptions({
      to: '/assets/$assetId',
      params: { assetId: of },
      search: { env },
    }),
  models: (of: string, env: Env) =>
    linkOptions({ to: '/models', search: { env, model: of } }),
  map: (of: string, env: Env) =>
    linkOptions({ to: '/map', search: { env, table: of } }),
  notebooks: (of: string, env: Env) =>
    linkOptions({ to: '/notebooks', search: { env, path: of } }),
  runs: (of: string, env: Env) =>
    linkOptions({ to: '/runs/$runId', params: { runId: of }, search: { env } }),
  changes: (of: string, env: Env) =>
    linkOptions({
      to: '/changes/$changeId',
      params: { changeId: of },
      search: { env },
    }),
  incidents: (of: string, env: Env) =>
    linkOptions({
      to: '/incidents/$incidentId',
      params: { incidentId: of },
      search: { env },
    }),
  jobs: (of: string, env: Env) =>
    linkOptions({
      to: '/pipelines/$jobName',
      params: { jobName: of },
      search: { env },
    }),
}
const opensAtOne = (page: string): page is keyof typeof at => page in at

const linkTo = ({ page, of }: ShownPage, env: Env) =>
  of && opensAtOne(page)
    ? at[page](of, env)
    : linkOptions({ to: whole[page], search: { env } })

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

/**
 * Opens the page that an answer ends with, unless that would get in the way. `begin` notes
 * where someone is when they ask, and `end` says whether their page was kept for what is on it.
 */
export function usePageOpener(env: Env) {
  const navigate = useNavigate()
  const { setOpen } = useAssistant()
  const path = useRouterState({ select: (state) => state.location.pathname })
  const typed = useTyped(path)
  const now = React.useRef(path)
  now.current = path
  const from = React.useRef(path)
  return {
    begin: () => {
      from.current = now.current
    },
    end: (pages: Array<ShownPage>): boolean => {
      const page = pages.find((one) => one.now)
      // Whoever went elsewhere meanwhile is busy there.
      if (!page || from.current !== now.current) return false
      if (typed()) return true
      if (coversThePage()) setOpen(false)
      void navigate(linkTo(page, env))
      return false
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
  /** It would have opened, and what someone typed on their page kept it from that. */
  kept: boolean
}) {
  const { setOpen } = useAssistant()
  if (!pages.length) return null
  return (
    <div className="flex flex-col items-start gap-1.5">
      {kept ? (
        <Said>
          There is something on this page that you may not have saved, so it
          stayed open.
        </Said>
      ) : null}
      {pages.map((page) => (
        <Link
          key={`${page.page} ${page.of ?? ''}`}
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
