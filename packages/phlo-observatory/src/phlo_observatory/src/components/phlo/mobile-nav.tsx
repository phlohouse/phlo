/** The menu on phones: the five areas along the bottom, and the pages of one along the top. */
import { Link } from '@tanstack/react-router'
import { SearchIcon } from 'lucide-react'
import { AskIconButton } from '@/components/ask/chat'
import { NotificationsButton } from '@/components/notifications/inbox'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { pageKey } from './nav-items'
import {
  BrandMark,
  EnvSwitcher,
  NavPageLink,
  badgeTones,
  ofWholeArea,
  useCurrentPage,
} from './sidebar'
import { ObservatoryRole } from './role-picker'
import { ThemeToggleButton } from './theme-switch'
import { useCommandPalette } from './command-palette'
import type { NavArea } from './nav-items'
import type { RolesOfSomeone } from './role-picker'
import type { NavBadges } from './sidebar'
import type { Env } from '@/lib/data/types'

/** Phone header: brand, environment, search, theme. Shown below the lg breakpoint. */
export function MobileTopBar({
  env,
  identity,
}: {
  env: Env
  identity: RolesOfSomeone
}) {
  const { setOpen } = useCommandPalette()
  return (
    <header className="flex h-14 shrink-0 items-center gap-2.5 border-b border-line bg-card px-4 lg:hidden">
      <Link
        to="/"
        search={{ env }}
        aria-label="phlo home"
        className="flex items-center gap-2.5 text-foreground"
      >
        <BrandMark className="size-7" />
      </Link>
      <EnvSwitcher env={env} compact />
      {identity.usable_roles.length > 1 || identity.role ? (
        <ObservatoryRole
          identity={identity}
          className="max-w-[30vw] text-xs text-muted-foreground"
        />
      ) : null}
      <Button
        variant="ghost"
        size="icon"
        onClick={() => setOpen(true)}
        aria-label="Search or do"
        className="ml-auto size-11"
      >
        <SearchIcon className="size-[18px]" />
      </Button>
      <AskIconButton />
      <NotificationsButton key={env} env={env} />
      <ThemeToggleButton />
    </header>
  )
}

/** The pages of the area someone is in. The sidebar shows these on wider screens. */
export function MobileAreaPages({
  env,
  menu,
}: {
  env: Env
  menu: Array<NavArea>
}) {
  const current = useCurrentPage(menu)
  const area = menu.find((item) => item.id === current?.area)
  if (!area || area.pages.length < 2) return null
  return (
    <nav
      aria-label={`${area.label} pages`}
      className="flex shrink-0 gap-1 overflow-x-auto border-b border-line bg-card px-3 [scrollbar-width:none] lg:hidden"
    >
      {area.pages.map((page) => {
        const on = current?.page === pageKey(page)
        return (
          <NavPageLink
            key={pageKey(page)}
            page={page}
            env={env}
            current={on}
            className={cn(
              'flex h-11 shrink-0 items-center border-b-2 border-transparent px-2 text-[13px] text-text-3',
              on && 'border-primary text-foreground',
            )}
          >
            {page.label}
          </NavPageLink>
        )
      })}
    </nav>
  )
}

export function MobileTabBar({
  env,
  menu,
  badges,
}: {
  env: Env
  menu: Array<NavArea>
  badges: NavBadges
}) {
  const current = useCurrentPage(menu)
  return (
    <nav
      aria-label="Mobile navigation"
      className="grid h-16 shrink-0 grid-cols-5 border-t border-line bg-card pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      {menu.map((area) => {
        const first = area.pages[0]
        if (!first) return null
        const on = current?.area === area.id
        const badge = ofWholeArea(badges[area.id])
        return (
          <NavPageLink
            key={area.id}
            page={first}
            env={env}
            current={on}
            className={cn(
              'relative flex flex-col items-center justify-center gap-1 text-xs text-muted-foreground hover:text-foreground',
              on && 'text-link hover:text-link',
            )}
          >
            <span className="relative">
              <area.Icon className="size-5" strokeWidth={1.7} />
              {badge ? (
                <span
                  aria-hidden
                  className={cn(
                    'absolute -top-1.5 -right-2.5 min-w-4 rounded-full px-1 text-center text-[10px] leading-4',
                    badgeTones[badge.tone],
                  )}
                >
                  {badge.count}
                </span>
              ) : null}
            </span>
            {area.label}
            {badge ? <span className="sr-only">, {badge.says}</span> : null}
          </NavPageLink>
        )
      })}
    </nav>
  )
}
