/** Defines the authenticated application shell and loads its shared status data. */
import * as React from 'react'
import {
  Outlet,
  createFileRoute,
  redirect,
  useRouterState,
} from '@tanstack/react-router'
import { AssistantProvider } from '@/components/ask/assistant'
import { ChatPanel } from '@/components/ask/chat'
import { Fold } from '@/components/ui/fold'
import { getEnvironments, getShell } from '@/lib/data/api/core'
import { environmentSearchSchema } from '@/lib/data/api/client'
import { RunsProvider } from '@/components/activity/runs'
import { navAreas } from '@/components/phlo/nav-items'
import { navBadges } from '@/components/phlo/nav-badges'
import { Sidebar } from '@/components/phlo/sidebar'
import {
  MobileAreaPages,
  MobileTabBar,
  MobileTopBar,
} from '@/components/phlo/mobile-nav'
import { CommandPaletteProvider } from '@/components/phlo/command-palette'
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

/**
 * App shell. Desktop: 248px sidebar + rounded main panel. Phones (< lg): top bar,
 * full-width panel and a bottom tab bar. Every page renders inside the panel.
 */
export const Route = createFileRoute('/_app')({
  validateSearch: environmentSearchSchema,
  beforeLoad: async ({ search, location }) => {
    const discovery = await getEnvironments({ data: search.env })
    if (discovery.selected !== search.env) {
      const url = new URL(location.href, 'http://route.invalid')
      url.searchParams.set('env', discovery.selected)
      throw redirect({
        href: `${url.pathname}${url.search}${url.hash}`,
        replace: true,
      })
    }
    return {
      environments: discovery.items,
      promotionSource: discovery.promotion_source_environment ?? null,
      // Whose clock schedules go by, and whose midnight starts a day.
      projectZone: discovery.timezone,
      // Whether refusals and changes go into the audit log.
      audited: discovery.audited,
    }
  },
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps }) => getShell({ data: deps.env }),
  pendingComponent: PageSkeleton,
  errorComponent: RouteError,
  component: AppLayout,
})

function AppLayout() {
  const {
    env,
    activity,
    services,
    health,
    me,
    panelErrors,
    availability,
    extensions = [],
    workspaceFeatures,
    disabledExtensions = [],
  } = Route.useLoaderData()
  const enabledExtensions = extensions.filter(
    (ext) => !disabledExtensions.includes(ext.name),
  )
  const actor = JSON.stringify([me.principal_type, me.subject])
  React.useEffect(() => {
    clearQueryWorkspacesForOtherActors(actor)
    if (typeof window === 'undefined') return
    window.addEventListener('pagehide', clearQueryWorkspaces)
    return () => {
      window.removeEventListener('pagehide', clearQueryWorkspaces)
      clearQueryWorkspaces()
    }
  }, [actor])
  const apiUnavailable = useRouterState({
    select: (s) => s.matches.some((match) => match.status === 'error'),
  })
  const menu = React.useMemo(
    () => navAreas(workspaceFeatures, enabledExtensions),
    // Read again only when the workspace itself was read again.
    [workspaceFeatures, extensions, disabledExtensions],
  )
  // Another role sees other things, so pages start again. These two keep what
  // someone typed there, and read their tables again themselves.
  const keepsWork = useRouterState({
    select: (s) =>
      s.matches.some((match) =>
        ['/_app/query', '/_app/notebooks'].includes(match.routeId),
      ),
  })
  const inRole = keepsWork ? actor : JSON.stringify([actor, me.role])
  const badges = apiUnavailable ? {} : navBadges(activity, services, health)

  return (
    <ActionAvailabilityProvider
      key={JSON.stringify([env, actor])}
      env={env}
      initial={availability}
    >
      <AssistantProvider env={env}>
        <TerminalsProvider>
          <RunsProvider env={env}>
            <CommandPaletteProvider env={env} menu={menu}>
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
                    identity={me}
                  />
                </div>
                <div className="flex min-w-0 flex-1 flex-col">
                  <MobileTopBar env={env} identity={me} />
                  <MobileAreaPages env={env} menu={menu} />
                  <main
                    id="main-content"
                    tabIndex={-1}
                    className="flex min-h-0 flex-1 flex-col overflow-hidden bg-card outline-none lg:my-2 lg:mr-2 lg:rounded-xl lg:border lg:border-border-card"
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
                            <PanelUnavailable
                              key={panel}
                              title={panel}
                              message={message}
                            />
                          ))}
                        </div>
                      </Fold>
                    ) : null}
                    <Outlet key={inRole} />
                    <TerminalDock env={env} />
                  </main>
                  <MobileTabBar env={env} menu={menu} badges={badges} />
                </div>
                <ChatPanel />
              </div>
            </CommandPaletteProvider>
          </RunsProvider>
        </TerminalsProvider>
      </AssistantProvider>
    </ActionAvailabilityProvider>
  )
}
