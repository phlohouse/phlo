/** The menu: phlo's own parts in the shared frame. */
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
import { AskButton } from '@/components/ask/chat'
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
import { Button } from '@/components/ui/button'
import {
  Sidebar as Menu,
  SidebarPerson,
  SidebarSection,
  sidebarLineClass,
} from '@/components/ui/sidebar'
import { currentPage } from '@/lib/navigation'
import { ThemeSwitch } from '@/components/ui/theme-switch'
import { useCommandPalette } from './command-palette'
import { KeyboardShortcuts } from './keyboard-shortcuts'
import { ObservatoryRole } from './role-picker'
import { Dot } from './status'
import { ToolLinks } from './tool-links'
import type { MenuBadges, RenderLink } from '@/lib/navigation'
import type { NavArea, NavAreaId } from './nav-items'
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

/** Where someone is in the menu. */
export function useCurrentPage(menu: Array<NavArea>) {
  const pathname = useRouterState({
    select: (state) => state.location.pathname,
  })
  return currentPage(menu, pathname)
}

/** Links of the menu keep the environment. */
export const linkIn =
  (env: Env): RenderLink =>
  (link) => <Link search={{ env }} {...link} />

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
        className={sidebarLineClass}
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
        className={sidebarLineClass}
      >
        {inside}
      </Link>
    )
  return (
    <Link
      to="/notebooks"
      search={{ env, path: item.id }}
      className={sidebarLineClass}
    >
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
  badges: MenuBadges<NavAreaId>
  tools: Array<WebPage>
  identity: { subject: string; email: string | null } & RolesOfSomeone
}) {
  const current = useCurrentPage(menu)
  const recent = useRecent(env)
  // Nobody is known while the API is away.
  const name = (identity.email ?? identity.subject) || 'You'
  return (
    <Menu
      data-check="menu"
      menu={menu}
      current={current}
      badges={badges}
      renderLink={linkIn(env)}
      top={
        <>
          <EnvSwitcher env={env} />
          <div className="flex flex-col gap-2">
            <div className="flex items-center gap-2">
              <QuickActionsButton />
              <BesideButton />
              <NotificationsButton key={env} env={env} tells />
            </div>
            <AskButton env={env} />
          </div>
        </>
      }
      bottom={
        <>
          <SidebarPerson
            name={name}
            title={identity.subject}
            detail={
              identity.subject ? (
                <ObservatoryRole
                  identity={identity}
                  className="text-xs text-muted-foreground"
                />
              ) : null
            }
            actions={<KeyboardShortcuts env={env} />}
          />
          <ThemeSwitch />
        </>
      }
    >
      <ToolLinks env={env} tools={tools} className={sidebarLineClass} />
      {recent.length ? (
        <SidebarSection title="Where you left off">
          {recent.map((item) => (
            <RecentLink key={`${item.kind}:${item.id}`} item={item} env={env} />
          ))}
        </SidebarSection>
      ) : null}
    </Menu>
  )
}
