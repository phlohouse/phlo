/** Defines the authenticated application shell and loads its shared status data. */
import * as React from 'react'
import {
  Outlet,
  createFileRoute,
  redirect,
  useRouterState,
} from '@tanstack/react-router'
import { AssistantProvider, useAssistant } from '@/components/ask/assistant'
import { ChatPanel } from '@/components/ask/chat'
import { Fold } from '@/components/ui/fold'
import { getEnvironments, getShell, nothingKnown } from '@/lib/data/api/core'
import { environmentSearchSchema, isAway, query } from '@/lib/data/api/client'
import { AwayPage, AwayStrip } from '@/components/phlo/away'
import { RunsProvider } from '@/components/activity/runs'
import { JobNamesProvider } from '@/components/jobs/job-name'
import { InstalledExtensions } from '@/lib/added-pages'
import { CapabilityPages } from '@/lib/capability-pages'
import { navAreas } from '@/components/phlo/nav-items'
import { navBadges } from '@/components/phlo/nav-badges'
import { Sidebar } from '@/components/phlo/sidebar'
import {
  MobileAreaPages,
  MobileTabBar,
  MobileTopBar,
} from '@/components/phlo/mobile-nav'
import { CommandPaletteProvider } from '@/components/phlo/command-palette'
import { WorkBar } from '@/components/work/bar'
import { TerminalDock } from '@/components/terminal/dock'
import { TerminalsProvider } from '@/components/terminal/terminals'
import { ActionAvailabilityProvider } from '@/components/phlo/action-availability'
import {
  PageSkeleton,
  PanelUnavailable,
  RouteError,
} from '@/components/phlo/states'
import {
  clearQueryWorkspaces,
  clearQueryWorkspacesForOtherActors,
} from '@/lib/query-workspace'
import { PanesProvider } from '@/components/panes/panes'
import { PaneStage } from '@/components/panes/stage'
import { usePane } from '@/lib/panes/context'
import { cn } from '@/lib/utils'
import { useWebPages } from '@/lib/web-pages'
import type { NavArea } from '@/components/phlo/nav-items'
import type { Known } from '@/lib/data/api/core'
import type { WebPage } from '@/lib/web-pages'

/** What this browser heard last. The server answers many people, so it keeps nothing here. */
let last: Partial<Known> | null = null

/** The answer, or what was known before while nothing answers. The menu then stays. */
async function orLast<TPart extends keyof Known>(
  part: TPart,
  answer: Promise<Known[TPart]>,
  env: string,
): Promise<Known[TPart] & { away: boolean }> {
  const inBrowser = typeof window !== 'undefined'
  try {
    const known = await answer
    if (inBrowser) last = { ...last, [part]: known }
    return { ...known, away: false }
  } catch (error) {
    // The browser says this when Observatory's own server is gone.
    if (!isAway(error) && !(inBrowser && error instanceof TypeError))
      throw error
    const known: Known[TPart] = last?.[part] ?? nothingKnown(env)[part]
    return { ...known, away: true }
  }
}

/** A shared lakehouse signs people in by itself: they go there, and come back to the page. */
async function environmentsOrSignIn(env: string, page: string) {
  const found = await getEnvironments({ data: env })
  if (!('signInAt' in found)) return found
  throw redirect({
    href: `${found.signInAt}?${query({ to: page })}`,
    reloadDocument: true,
  })
}

/** Pages beside each other ask for the same at once. One answer serves them all. */
let asking: { env: string; answer: Promise<Known['shell']> } | null = null
function askShell(env: string) {
  if (typeof window === 'undefined') return getShell({ data: env })
  if (asking?.env === env) return asking.answer
  const mine = {
    env,
    answer: getShell({ data: env }).finally(() => {
      if (asking === mine) asking = null
    }),
  }
  asking = mine
  return mine.answer
}

/**
 * App shell. Desktop: sidebar + rounded main panel, with a line to drag between them. Phones (< lg): top bar,
 * full-width panel and a bottom tab bar. Every page renders inside the panel.
 */
export const Route = createFileRoute('/_app')({
  validateSearch: environmentSearchSchema,
  beforeLoad: async ({ search, location }) => {
    const { away, ...discovery } = await orLast(
      'environments',
      environmentsOrSignIn(search.env, location.href),
      search.env,
    )
    if (discovery.selected !== search.env) {
      const url = new URL(location.href, 'http://route.invalid')
      url.searchParams.set('env', discovery.selected)
      throw redirect({
        href: `${url.pathname}${url.search}${url.hash}`,
        replace: true,
      })
    }
    return {
      away,
      environments: discovery.items,
      promotionSource: discovery.promotion_source_environment ?? null,
      // Whose clock schedules go by, and whose midnight starts a day.
      projectZone: discovery.timezone,
      // Whether refusals and changes go into the audit log.
      audited: discovery.audited,
      // The pages that are there because something installed can fill them.
      capabilityPages: discovery.capability_pages,
    }
  },
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps: { env }, context: { away } }) =>
    away
      ? (last?.shell ?? nothingKnown(env).shell)
      : orLast('shell', askShell(env), env),
  pendingComponent: PageSkeleton,
  errorComponent: RouteError,
  component: AppLayout,
})

/** The page of the browser's address has the shell around it. One beside it is inside. */
function AppLayout() {
  return usePane() ? <OpenPage /> : <Shell />
}

function Shell() {
  const { away, capabilityPages } = Route.useRouteContext()
  const { env, me, services, availability, extensions, workspaceFeatures } =
    Route.useLoaderData()
  const actor = JSON.stringify([me.principal_type, me.subject])
  React.useEffect(() => {
    // Nobody is known yet, so nobody else's work can be told from theirs.
    if (!me.subject) return
    clearQueryWorkspacesForOtherActors(actor)
    if (typeof window === 'undefined') return
    window.addEventListener('pagehide', clearQueryWorkspaces)
    return () => {
      window.removeEventListener('pagehide', clearQueryWorkspaces)
      clearQueryWorkspaces()
    }
  }, [actor, me.subject])
  const menu = React.useMemo(
    () => navAreas(workspaceFeatures, extensions, capabilityPages),
    [workspaceFeatures, extensions, capabilityPages],
  )
  const owner = JSON.stringify([env, actor])
  const tools = useWebPages(services)

  return (
    <InstalledExtensions value={extensions}>
      <CapabilityPages value={capabilityPages}>
        <ActionAvailabilityProvider
          key={owner}
          env={env}
          initial={availability}
        >
          <PanesProvider env={env} owner={owner}>
            <AssistantProvider env={env} owner={owner} away={away}>
              <TerminalsProvider role={me.role}>
                <JobNamesProvider env={env}>
                  <RunsProvider env={env}>
                    <CommandPaletteProvider env={env} menu={menu} tools={tools}>
                      <Frame env={env} menu={menu} tools={tools} />
                    </CommandPaletteProvider>
                  </RunsProvider>
                </JobNamesProvider>
              </TerminalsProvider>
            </AssistantProvider>
          </PanesProvider>
        </ActionAvailabilityProvider>
      </CapabilityPages>
    </InstalledExtensions>
  )
}

/** The menu, and what lies around the pages. It goes by the page that someone works in. */
function Frame({
  env,
  menu,
  tools,
}: {
  env: string
  menu: Array<NavArea>
  tools: Array<WebPage>
}) {
  const { away } = Route.useRouteContext()
  const { activity, services, health, asked, upkeep, me, panelErrors } =
    Route.useLoaderData()
  const apiUnavailable = useRouterState({
    select: (s) => s.matches.some((match) => match.status === 'error'),
  })
  const badges = apiUnavailable
    ? {}
    : navBadges(activity, services, health, asked, upkeep)
  return (
    <div className="flex h-dvh overflow-hidden bg-background">
      <a
        href="#main-content"
        className="fixed top-2 left-2 z-[100] -translate-y-16 rounded-md bg-card px-4 py-2 font-medium text-foreground focus:translate-y-0 focus:shadow-dialog focus:outline-2 focus:outline-offset-2 focus:outline-ring"
      >
        Skip to main content
      </a>
      <div className="hidden lg:flex">
        <Sidebar
          env={env}
          menu={menu}
          badges={badges}
          tools={tools}
          identity={me}
        />
      </div>
      <PagePart
        top={
          <>
            <MobileTopBar env={env} identity={me} />
            <MobileAreaPages env={env} menu={menu} />
          </>
        }
        foot={<WorkBar env={env} />}
        bottom={<MobileTabBar env={env} menu={menu} badges={badges} />}
      >
        {panelErrors.length ? (
          <Fold
            title={
              <>
                {panelErrors
                  .map(({ panel }) => `${panel} unavailable`)
                  .join(' · ')}
                . Details and retry
              </>
            }
            className="shrink-0 border-b"
          >
            <div className="mt-2 grid max-h-[40vh] gap-2 overflow-auto lg:grid-cols-3">
              {panelErrors.map(({ panel, message }) => (
                <PanelUnavailable key={panel} title={panel} message={message} />
              ))}
            </div>
          </Fold>
        ) : null}
        {away ? null : <AwayStrip env={env} />}
        <PaneStage>
          <OpenPage />
        </PaneStage>
        <TerminalDock env={env} />
      </PagePart>
      <ChatPanel />
    </div>
  )
}

function OpenPage() {
  const { away } = Route.useRouteContext()
  const { me } = Route.useLoaderData()
  // Another role sees other things, so pages start again. These two keep what
  // someone typed there, and read their tables again themselves.
  const keepsWork = useRouterState({
    select: (s) =>
      s.matches.some((match) =>
        ['/_app/query', '/_app/notebooks'].includes(match.routeId),
      ),
  })
  if (away) return <AwayPage />
  const someone = [me.principal_type, me.subject]
  return (
    <Outlet key={JSON.stringify(keepsWork ? someone : [...someone, me.role])} />
  )
}

/** The main panel, with the bars that a phone has above and below it. */
function PagePart({
  top,
  foot,
  bottom,
  children,
}: {
  top: React.ReactNode
  /** Below whatever page is open. */
  foot: React.ReactNode
  bottom: React.ReactNode
  children: React.ReactNode
}) {
  // The chat is then the page. This one stays, so that what runs in its terminals goes on.
  const { full } = useAssistant()
  return (
    <div className={cn('flex min-w-0 flex-1 flex-col', full && 'hidden')}>
      {top}
      <main
        id={full ? undefined : 'main-content'}
        tabIndex={-1}
        className="flex min-h-0 flex-1 flex-col overflow-hidden bg-card outline-none lg:my-2 lg:mr-2 lg:rounded-xl lg:border lg:border-border-card"
      >
        {children}
        {full ? null : foot}
      </main>
      {bottom}
    </div>
  )
}
