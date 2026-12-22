/** Renders desktop navigation, environment selection, and quick actions. */
import * as React from 'react'
import { Link, getRouteApi } from '@tanstack/react-router'
import {
  CheckIcon,
  ChevronDownIcon,
  FileWarningIcon,
  PuzzleIcon,
  SearchIcon,
} from 'lucide-react'
import { NotificationsButton } from '@/components/notifications/inbox'
import {
  environmentServices,
  serviceHealthLabel,
  serviceHealthTone,
} from '@/lib/data/api/client'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Kbd } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import { navItems } from './nav-items'
import { Dot } from './status'
import { ThemeSwitch } from './theme-switch'
import { useCommandPalette } from './command-palette'
import { KeyboardShortcuts } from './keyboard-shortcuts'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { InstalledExtension } from '@/lib/data/api/extensions'
import type { IncidentRecord } from '@/lib/data/api/incidents'
import type { WorkspaceFeatures } from '@/lib/data/api/settings'
import type { Env } from '@/lib/data/types'

export function BrandMark({ className }: { className?: string }) {
  return (
    <img
      src="/phlo-mark.svg"
      alt=""
      aria-hidden
      draggable={false}
      className={cn('size-6 shrink-0 object-contain', className)}
    />
  )
}

export function EnvPill({ env }: { env: Env }) {
  return (
    <span className="rounded-[5px] border border-border-strong px-1.5 py-px text-xs text-muted-foreground">
      {env}
    </span>
  )
}

/** Brand and operator-configured environment selection. */
export function EnvSwitcher({
  env,
  compact = false,
}: {
  env: Env
  compact?: boolean
}) {
  const { environments } = getRouteApi('/_app').useRouteContext()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={
          compact ? `Environment: ${env}. Switch environment` : undefined
        }
        className={cn(
          'flex cursor-pointer items-center gap-2.5 rounded-lg px-2 py-1 text-foreground outline-none hover:bg-nav-hover focus-visible:outline-2 focus-visible:outline-ring',
          !compact && 'w-full',
        )}
      >
        {compact ? null : (
          <>
            <BrandMark />
            <span className="text-[15px] font-semibold">phlo</span>
          </>
        )}
        <EnvPill env={env} />
        <ChevronDownIcon
          className={cn(
            'size-3.5 text-muted-foreground',
            !compact && 'ml-auto',
          )}
        />
      </DropdownMenuTrigger>
      <DropdownMenuContent className="w-[280px]">
        <DropdownMenuLabel>Switch environment</DropdownMenuLabel>
        {environments.map((item) => (
          <DropdownMenuItem
            key={item.env}
            render={<Link to="/" search={{ env: item.env }} />}
            className={cn('items-start', env === item.env && 'bg-soft')}
          >
            <Dot
              tone={item.status === 'available' ? 'ok' : 'warn'}
              size="md"
              className="mt-1.5"
            />
            <span className="flex min-w-0 flex-1 flex-col gap-0.5">
              <span className="truncate font-medium">{item.env}</span>
              <span className="text-[12.5px] text-muted-foreground">
                {item.status === 'available' ? 'Available' : 'Unavailable'} API
                environment
              </span>
            </span>
            {env === item.env ? (
              <CheckIcon className="mt-1 size-3.5 text-link" />
            ) : null}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export function QuickActionsButton() {
  const { setOpen } = useCommandPalette()
  return (
    <button
      type="button"
      onClick={() => setOpen(true)}
      className="flex h-9 w-full cursor-pointer items-center gap-2.5 rounded-lg border border-border bg-card px-2.5 text-sm text-text-2 hover:bg-raised"
    >
      <SearchIcon className="size-4" />
      <span>Quick actions</span>
      <Kbd className="ml-auto">⌘K</Kbd>
    </button>
  )
}

const itemCls =
  'flex h-[29px] items-center gap-2.5 rounded-[7px] px-2.5 text-[13.5px] text-text-2 hover:bg-nav-hover hover:text-foreground'
const activeCls = 'bg-nav-on text-foreground hover:bg-nav-on'
const sectionHeaderCls =
  'mt-2.5 first:mt-0 px-2.5 pb-0.5 text-[10.5px] font-medium tracking-wider uppercase text-text-3'

const featureGateByRoute: Partial<Record<string, keyof WorkspaceFeatures>> = {
  '/notebooks': 'notebooks',
  '/data-products': 'dataProducts',
  '/metrics': 'metrics',
  '/query': 'query',
  '/transform': 'transform',
}

export function Sidebar({
  env,
  openIncidentCount,
  incidents,
  services,
  extensions = [],
  workspaceFeatures,
  identity,
}: {
  env: Env
  openIncidentCount: number | null
  incidents: Array<IncidentRecord>
  services: ObservatoryServiceList['items'] | null
  extensions?: Array<InstalledExtension>
  workspaceFeatures?: WorkspaceFeatures
  identity: { subject: string; email: string | null; roles: Array<string> }
}) {
  const calm = openIncidentCount === 0
  const visibleServices = environmentServices(services ?? [])
  const visibleNavItems = navItems.filter((item) => {
    const featureKey = featureGateByRoute[item.to]
    if (!featureKey || !workspaceFeatures) return true
    return workspaceFeatures[featureKey]
  })
  const extensionNavItems = extensions
    .filter((ext) =>
      (ext.manifest.ui?.routes ?? []).some((route) => Boolean(route.module)),
    )
    .flatMap((ext) =>
      (ext.manifest.ui?.nav ?? []).map((item) => ({
        extensionName: ext.name,
        title: item.title,
        to: item.to,
      })),
    )
  const groupedSections = (
    [
      { id: 'observe', label: 'Observe' },
      { id: 'data', label: 'Data' },
      { id: 'build', label: 'Build' },
    ] as const
  ).map((section) => ({
    ...section,
    items: visibleNavItems.filter((item) => item.section === section.id),
  }))
  const footerNavItems = visibleNavItems.filter(
    (item) => item.section === 'footer',
  )
  return (
    <nav
      aria-label="Primary navigation"
      className="flex h-full w-[248px] shrink-0 flex-col gap-3 px-2.5 py-3"
    >
      <EnvSwitcher env={env} />
      <div className="flex items-center gap-2">
        <QuickActionsButton />
        <NotificationsButton key={env} env={env} />
      </div>

      <div
        role="region"
        tabIndex={0}
        aria-label="Primary navigation and open incidents"
        className="min-h-0 flex-1 overflow-y-auto outline-none focus-visible:outline-2 focus-visible:outline-ring"
      >
        <div className="flex flex-col gap-0.5 pb-2">
          {groupedSections.map((section) => {
            const showExtensionsHere =
              section.id === 'data' && extensionNavItems.length > 0
            if (section.items.length === 0 && !showExtensionsHere) return null
            return (
              <React.Fragment key={section.id}>
                <div className={sectionHeaderCls}>{section.label}</div>
                {section.items.map(({ to, label, Icon, exact }) => (
                  <Link
                    key={to}
                    to={to}
                    search={{ env }}
                    activeOptions={{ exact }}
                    className={itemCls}
                    activeProps={{
                      className: activeCls,
                      'aria-current': 'page',
                    }}
                  >
                    <Icon className="size-4 shrink-0" strokeWidth={1.7} />
                    <span className="min-w-0 truncate">{label}</span>
                    {to === '/incidents' &&
                    openIncidentCount !== null &&
                    openIncidentCount > 0 ? (
                      <span className="ml-auto rounded-[5px] bg-bad px-1.5 py-px text-xs text-white">
                        {openIncidentCount}
                      </span>
                    ) : null}
                  </Link>
                ))}
                {showExtensionsHere
                  ? extensionNavItems.map((ext) => (
                      <Link
                        key={`${ext.extensionName}:${ext.to}`}
                        to="/extensions/$name"
                        params={{ name: ext.extensionName }}
                        search={{ env }}
                        className={itemCls}
                        activeProps={{
                          className: activeCls,
                          'aria-current': 'page',
                        }}
                      >
                        <PuzzleIcon
                          className="size-4 shrink-0"
                          strokeWidth={1.7}
                        />
                        <span className="min-w-0 truncate">{ext.title}</span>
                      </Link>
                    ))
                  : null}
              </React.Fragment>
            )
          })}
        </div>

        {openIncidentCount === null ? (
          <div className="mt-2 flex flex-col gap-1 border-t border-line-soft pt-2">
            <div className="px-2.5 text-[10.5px] font-medium tracking-wider uppercase text-text-3">
              Open incidents
            </div>
            <p className="m-0 px-2.5 text-[12.5px] text-text-3">
              Incident status is unavailable.
            </p>
          </div>
        ) : !calm && incidents.length > 0 ? (
          <div className="mt-2 flex min-h-0 flex-col gap-0.5 border-t border-line-soft pt-2">
            <div className="px-2.5 pb-1 text-[10.5px] font-medium tracking-wider uppercase text-text-3">
              Open incidents
            </div>
            {incidents.map((incident) => (
              <Link
                key={incident.id}
                to="/incidents/$incidentId"
                params={{ incidentId: incident.id }}
                search={{ env }}
                className={cn(itemCls, 'text-[13px]')}
                activeProps={{ className: activeCls }}
              >
                <span
                  className="inline-flex size-5 shrink-0 items-center justify-center rounded-md bg-soft text-text-3"
                  aria-hidden
                >
                  <FileWarningIcon className="size-3" />
                </span>
                <span className="min-w-0 truncate">{incident.title}</span>
              </Link>
            ))}
          </div>
        ) : null}
      </div>

      {footerNavItems.length > 0 ? (
        <div className="flex flex-col gap-0.5 border-t border-border pt-2">
          {footerNavItems.map(({ to, label, Icon, exact }) => (
            <Link
              key={to}
              to={to}
              search={{ env }}
              activeOptions={{ exact }}
              className={itemCls}
              activeProps={{ className: activeCls, 'aria-current': 'page' }}
            >
              <Icon className="size-4 shrink-0" strokeWidth={1.7} />
              <span className="min-w-0 truncate">{label}</span>
            </Link>
          ))}
        </div>
      ) : null}

      <div className="flex flex-col gap-1.5 border-t border-border px-2.5 pt-2.5 pb-1">
        <div className="text-xs tracking-wide text-muted-foreground">
          Services · {env}
        </div>
        {visibleServices.length === 0 ? (
          <p className="m-0 text-[13px] text-text-3">
            {services === null
              ? 'Service status is unavailable.'
              : 'No environment health checks are configured.'}
          </p>
        ) : null}
        <div
          role="region"
          aria-label="Service health observations"
          tabIndex={0}
          className="flex max-h-48 flex-col gap-2 overflow-y-auto outline-none focus-visible:outline-2 focus-visible:outline-solid focus-visible:outline-ring"
        >
          {visibleServices.map((s) => {
            const state = serviceHealthLabel(s)
            return (
              <div
                key={s.id}
                className="flex items-center gap-2 text-[13px] text-text-2"
              >
                <Dot tone={serviceHealthTone(s)} />
                <span
                  className="min-w-0 flex-1 truncate"
                  title={s.detail ? `${s.id}: ${s.detail}` : s.id}
                >
                  {s.id}
                </span>
                <span className="ml-auto shrink-0 font-mono text-xs text-muted-foreground">
                  {state}
                </span>
              </div>
            )
          })}
        </div>
        <div
          role="group"
          className="min-w-0 border-t border-line pt-2 text-xs text-muted-foreground"
          aria-label="Signed-in identity"
        >
          <div className="truncate" title={identity.subject}>
            {identity.email ?? identity.subject}
          </div>
          <div>{identity.roles.join(', ') || 'No assigned roles'}</div>
        </div>
        <ThemeSwitch className="mt-1" />
        <KeyboardShortcuts env={env} />
      </div>
    </nav>
  )
}
