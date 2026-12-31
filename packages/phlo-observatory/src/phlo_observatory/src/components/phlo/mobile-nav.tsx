/** The bar at the top of a phone. */
import { Link } from '@tanstack/react-router'
import { SearchIcon } from 'lucide-react'
import { AskIconButton } from '@/components/ask/chat'
import { NotificationsButton } from '@/components/notifications/inbox'
import { Button } from '@/components/ui/button'
import { ThemeMenuButton } from '@/components/ui/theme-switch'
import { BrandMark, EnvSwitcher } from './sidebar'
import { ObservatoryRole } from './role-picker'
import { useCommandPalette } from './command-palette'
import type { RolesOfSomeone } from './role-picker'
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
      <ThemeMenuButton />
    </header>
  )
}
