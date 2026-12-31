/** The menu: five areas, with the pages of the one you are in. */
import * as React from 'react'
import { Link, getRouteApi, useRouterState } from '@tanstack/react-router'
import {
  CheckIcon,
  ChevronDownIcon,
  Columns2Icon,
  DatabaseIcon,
  FileOutputIcon,
  NotebookIcon,
  SearchIcon,
  WorkflowIcon,
} from 'lucide-react'
import { JobName } from '@/components/jobs/job-name'
import { AskButton, FloLink } from '@/components/ask/chat'
import { NotificationsButton } from '@/components/notifications/inbox'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from '@/components/ui/menu'
import { Kbd } from '@/components/ui/separator'
import { usePanes } from '@/lib/panes/context'
import { useRecent } from '@/lib/recent'
import { cn } from '@/lib/utils'
import { Heading } from '@/components/ui/heading'
import { ResizeLine } from '@/components/ui/resize'
import { Button } from '@/components/ui/button'
import { StateMark } from '@/components/ui/marks'
import { useCommandPalette } from './command-palette'
import { KeyboardShortcuts } from './keyboard-shortcuts'
import { currentPage } from './nav-items'
import { ObservatoryRole } from './role-picker'
import { Dot } from './status'
import { ThemeSwitch } from './theme-switch'
import { ToolLinks } from './tool-links'
import type { NavArea, NavAreaId, NavPage } from './nav-items'
import type { RolesOfSomeone } from './role-picker'
import type { Recent } from '@/lib/recent'
import type { WebPage } from '@/lib/web-pages'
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
    <span
      title={env}
      className="min-w-0 truncate rounded-[5px] border border-border-strong px-1.5 py-px text-xs text-muted-foreground"
    >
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
        {env ? <EnvPill env={env} /> : null}
        <ChevronDownIcon
          className={cn(
            'size-3.5 shrink-0 text-muted-foreground',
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
                {item.status === 'available'
                  ? 'Works now'
                  : 'Can’t be reached now'}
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
      title="Search or do (⌘ / Ctrl K)"
      className="min-w-0 flex-1 shrink justify-start gap-2.5 px-2.5"
    >
      <SearchIcon className="size-4" />
      {/* One line high: what has no room goes to the next line, out of sight. */}
      <span className="flex h-5 min-w-0 flex-1 flex-wrap gap-x-1 overflow-hidden leading-5">
        <span>Search</span> <span>or do</span>{' '}
        <Kbd className="ml-auto h-5 leading-4">⌘K</Kbd>
      </span>
    </Button>
  )
}

function BesideButton() {
  const { askBeside } = useCommandPalette()
  const room = usePanes()?.hasRoom ?? false
  return (
    <Button
      variant="outline"
      size="icon"
      className="size-9"
      onClick={askBeside}
      disabled={!room}
      aria-label="Open a page beside this one"
      title={
        room
          ? 'Open a page beside this one (\\). Alt and a click does that with any link.'
          : 'There is no room for one more page. A wider window has some.'
      }
    >
      <Columns2Icon />
    </Button>
  )
}

/** What needs someone's attention in an area, or runs, how many, and the page that shows it. */
export type NavBadge = {
  count: number
  tone: 'bad' | 'warn' | 'now'
  says: string
  page: NavPage['to']
}
/** Only what is so now, so an area that is fine and quiet has none. */
export type NavBadges = Partial<Record<NavAreaId, Array<NavBadge>>>

/** One number for all that needs someone in an area. */
export const ofWholeArea = (all: Array<NavBadge> = []) => {
  const badges = all.filter(({ tone }) => tone !== 'now')
  return badges.length
    ? {
        count: badges.reduce((sum, { count }) => sum + count, 0),
        tone: badges.some(({ tone }) => tone === 'bad')
          ? ('bad' as const)
          : ('warn' as const),
        says: badges.map(({ says }) => says).join(', '),
      }
    : null
}

export const badgeTones = {
  bad: 'bg-bad text-white',
  warn: 'bg-warn-wash text-warn-ink',
  now: 'flex items-center gap-1 text-text-3',
}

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
      search={{ env }}
      aria-current={current ? 'page' : undefined}
      {...props}
    />
  )
}

function CountBadge({ count, tone, says }: Omit<NavBadge, 'page'>) {
  return (
    <span
      title={says}
      className={cn('rounded-[5px] px-1.5 py-px text-xs', badgeTones[tone])}
    >
      {tone === 'now' ? <StateMark tone="now" /> : null}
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
  badges = [],
}: {
  area: NavArea
  env: Env
  current: ReturnType<typeof useCurrentPage>
  badges?: Array<NavBadge>
}) {
  const first = area.pages[0]
  if (!first) return null
  const here = current?.area === area.id
  const alone = area.pages.length === 1
  // With the pages in sight, each number sits beside the one it is about.
  const inside = here && !alone
  const needed = inside ? null : ofWholeArea(badges)
  const going = inside ? undefined : badges.find(({ tone }) => tone === 'now')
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
        <span className="ml-auto flex items-center">
          {going ? <CountBadge {...going} /> : null}
          {needed ? <CountBadge {...needed} /> : null}
        </span>
      </NavPageLink>
      {here && !alone ? (
        <ul className="my-1 ml-[17px] flex list-none flex-col gap-0.5 border-l border-border p-0 pl-2">
          {area.pages.map((page) => {
            const on = current.page === page.to
            const about = badges
              .filter((badge) => badge.page === page.to)
              // What needs someone is last, where it is in the other rows.
              .toReversed()
            return (
              <li key={page.to}>
                <NavPageLink
                  page={page}
                  env={env}
                  current={on}
                  className={cn(subCls, on && onCls)}
                >
                  <span className="min-w-0 truncate">{page.label}</span>
                  <span className="ml-auto flex items-center">
                    {about.map(({ page: _page, ...badge }) => (
                      <CountBadge key={badge.tone} {...badge} />
                    ))}
                  </span>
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
        {item.kind === 'job' ? <JobName id={item.id} /> : item.label}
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
        to="/jobs/$jobName"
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
  tools,
  identity,
}: {
  env: Env
  menu: Array<NavArea>
  badges: NavBadges
  tools: Array<WebPage>
  identity: { subject: string; email: string | null } & RolesOfSomeone
}) {
  const current = useCurrentPage(menu)
  const recent = useRecent(env)
  // Nobody is known while the API is away.
  const name = (identity.email ?? identity.subject) || 'You'
  return (
    <nav
      aria-label="Primary navigation"
      data-check="menu"
      className="relative flex h-full w-(--menu-width) shrink-0 flex-col gap-3 px-2.5 py-3"
    >
      <EnvSwitcher env={env} />
      <div className="flex flex-col gap-2">
        <div className="flex items-center gap-2">
          <QuickActionsButton />
          <BesideButton />
          <NotificationsButton key={env} env={env} tells />
        </div>
        <AskButton />
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto">
        <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
          {menu.map((area) => (
            <React.Fragment key={area.id}>
              <Area
                area={area}
                env={env}
                current={current}
                badges={badges[area.id]}
              />
              {area.id === 'home' ? (
                <FloLink
                  env={env}
                  className={(here) => cn(rowCls, here && onCls)}
                />
              ) : null}
            </React.Fragment>
          ))}
        </ul>
        <ToolLinks env={env} tools={tools} className={subCls} />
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
            {identity.subject ? (
              <ObservatoryRole
                identity={identity}
                className="text-xs text-muted-foreground"
              />
            ) : null}
          </div>
          <KeyboardShortcuts env={env} />
        </div>
        <ThemeSwitch />
      </div>
      <ResizeLine
        name="menu"
        label="Width of the menu"
        sizes="from-right-edge"
        className="block translate-x-[0.5px]"
      />
    </nav>
  )
}
