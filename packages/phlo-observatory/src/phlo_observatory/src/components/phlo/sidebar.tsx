/** The menu: five areas, with the pages of the one you are in. */
import { Link, getRouteApi, useRouterState } from '@tanstack/react-router'
import {
  CheckIcon,
  ChevronDownIcon,
  DatabaseIcon,
  FileOutputIcon,
  NotebookIcon,
  SearchIcon,
  WorkflowIcon,
} from 'lucide-react'
import { NotificationsButton } from '@/components/notifications/inbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Kbd } from '@/components/ui/separator'
import { useRecent } from '@/lib/recent'
import { cn } from '@/lib/utils'
import { Heading } from '@/components/ui/heading'
import { Button } from '@/components/ui/button'
import { useCommandPalette } from './command-palette'
import { KeyboardShortcuts } from './keyboard-shortcuts'
import { currentPage, pageKey } from './nav-items'
import { ObservatoryRole } from './role-picker'
import { Dot } from './status'
import { ThemeSwitch } from './theme-switch'
import type * as React from 'react'
import type { NavArea, NavAreaId, NavPage } from './nav-items'
import type { RolesOfSomeone } from './role-picker'
import type { Recent } from '@/lib/recent'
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
    <Button
      variant="outline"
      size="lg"
      onClick={() => setOpen(true)}
      className="min-w-0 flex-1 shrink justify-start gap-2.5 px-2.5"
    >
      <SearchIcon className="size-4" />
      <span>Search or do</span>
      <Kbd className="ml-auto">⌘K</Kbd>
    </Button>
  )
}

/** What needs someone's attention in an area, how many, and the page that shows it. */
export type NavBadge = { count: number; says: string; page: NavPage['to'] }
export type NavBadges = Partial<Record<NavAreaId, NavBadge>>

/** Where someone is in the menu. */
export function useCurrentPage(menu: Array<NavArea>) {
  const pathname = useRouterState({
    select: (state) => state.location.pathname,
  })
  return currentPage(menu, pathname)
}

/** A link to a page of the menu. */
export function NavPageLink({
  page,
  env,
  current,
  ...props
}: {
  page: NavPage
  env: Env
  current: boolean
  className?: string
  children: React.ReactNode
}) {
  return (
    <Link
      to={page.to}
      params={page.extension ? { name: page.extension } : undefined}
      search={{ env }}
      aria-current={current ? 'page' : undefined}
      {...props}
    />
  )
}

function CountBadge({ count, says }: NavBadge) {
  return (
    <span
      title={says}
      className="ml-auto rounded-[5px] bg-bad px-1.5 py-px text-xs text-white"
    >
      <span aria-hidden>{count}</span>
      <span className="sr-only">{says}</span>
    </span>
  )
}

const rowCls =
  'flex h-9 items-center gap-2.5 rounded-lg px-2.5 text-[13.5px] text-text-2 hover:bg-nav-hover hover:text-foreground'
const subCls =
  'flex h-[30px] items-center gap-2 rounded-[7px] px-2.5 text-[13px] text-text-2 hover:bg-nav-hover hover:text-foreground'
const onCls = 'bg-nav-on text-foreground hover:bg-nav-on'

function Area({
  area,
  env,
  current,
  badge,
}: {
  area: NavArea
  env: Env
  current: ReturnType<typeof useCurrentPage>
  badge?: NavBadge
}) {
  const first = area.pages[0]
  if (!first) return null
  const here = current?.area === area.id
  const alone = area.pages.length === 1
  const needed = badge && badge.count > 0 ? badge : undefined
  // With the pages in sight, the number sits beside the one it is about.
  const beside =
    here && !alone && area.pages.some((page) => page.to === needed?.page)
  return (
    <li>
      <NavPageLink
        page={first}
        env={env}
        current={here && alone}
        className={cn(
          rowCls,
          here && alone && onCls,
          here && 'text-foreground',
        )}
      >
        <area.Icon className="size-4 shrink-0" strokeWidth={1.7} />
        {area.label}
        {needed && !beside ? <CountBadge {...needed} /> : null}
      </NavPageLink>
      {here && !alone ? (
        <ul className="my-1 ml-[17px] flex list-none flex-col gap-0.5 border-l border-border p-0 pl-2">
          {area.pages.map((page) => {
            const on = current.page === pageKey(page)
            return (
              <li key={pageKey(page)}>
                <NavPageLink
                  page={page}
                  env={env}
                  current={on}
                  className={cn(subCls, on && onCls)}
                >
                  <span className="min-w-0 truncate">{page.label}</span>
                  {needed?.page === page.to ? <CountBadge {...needed} /> : null}
                </NavPageLink>
              </li>
            )
          })}
        </ul>
      ) : null}
    </li>
  )
}

const recentIcon = {
  table: DatabaseIcon,
  file: FileOutputIcon,
  notebook: NotebookIcon,
  job: WorkflowIcon,
}

function RecentLink({ item, env }: { item: Recent; env: Env }) {
  const Icon = recentIcon[item.kind]
  const inside = (
    <>
      <Icon className="size-3.5 shrink-0" strokeWidth={1.7} />
      <span className="min-w-0 truncate" title={item.id}>
        {item.label}
      </span>
    </>
  )
  if (item.kind === 'table' || item.kind === 'file')
    return (
      <Link
        to="/assets/$assetId"
        params={{ assetId: item.id }}
        search={{ env }}
        className={subCls}
      >
        {inside}
      </Link>
    )
  if (item.kind === 'job')
    return (
      <Link
        to="/pipelines/$jobName"
        params={{ jobName: item.id }}
        search={{ env }}
        className={subCls}
      >
        {inside}
      </Link>
    )
  return (
    <Link to="/notebooks" search={{ env, path: item.id }} className={subCls}>
      {inside}
    </Link>
  )
}

export function Sidebar({
  env,
  menu,
  badges,
  identity,
}: {
  env: Env
  menu: Array<NavArea>
  badges: NavBadges
  identity: { subject: string; email: string | null } & RolesOfSomeone
}) {
  const current = useCurrentPage(menu)
  const recent = useRecent(env)
  const name = identity.email ?? identity.subject
  return (
    <nav
      aria-label="Primary navigation"
      data-check="menu"
      className="flex h-full w-[248px] shrink-0 flex-col gap-3 px-2.5 py-3"
    >
      <EnvSwitcher env={env} />
      <div className="flex items-center gap-2">
        <QuickActionsButton />
        <NotificationsButton key={env} env={env} />
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto">
        <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
          {menu.map((area) => (
            <Area
              key={area.id}
              area={area}
              env={env}
              current={current}
              badge={badges[area.id]}
            />
          ))}
        </ul>
        {recent.length ? (
          <section aria-labelledby="recent-heading">
            <Heading
              level={2}
              size="label"
              id="recent-heading"
              className="px-2.5 pb-1"
            >
              Where you left off
            </Heading>
            {recent.map((item) => (
              <RecentLink
                key={`${item.kind}:${item.id}`}
                item={item}
                env={env}
              />
            ))}
          </section>
        ) : null}
      </div>

      <div className="flex flex-col gap-2.5 border-t border-border px-2.5 pt-3 pb-1">
        <div
          role="group"
          aria-label="Signed-in identity"
          className="flex min-w-0 items-center gap-2.5"
        >
          <span
            aria-hidden
            className="inline-flex size-7 shrink-0 items-center justify-center rounded-full bg-foreground text-xs font-medium text-background"
          >
            {name.charAt(0).toUpperCase()}
          </span>
          <div className="min-w-0 flex-1 text-[13px]">
            <div className="truncate" title={identity.subject}>
              {name}
            </div>
            <ObservatoryRole
              identity={identity}
              className="text-xs text-muted-foreground"
            />
          </div>
          <KeyboardShortcuts env={env} />
        </div>
        <ThemeSwitch />
      </div>
    </nav>
  )
}
