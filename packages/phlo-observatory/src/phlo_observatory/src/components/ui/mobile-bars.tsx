/** The menu on phones: the areas along the bottom, and the pages of one along the top. */
import * as React from 'react'
import { badgeTones, ofWholeArea, plainLink } from '@/lib/navigation'
import { cn } from '@/lib/utils'
import type {
  MenuArea,
  MenuBadges,
  MenuPlace,
  RenderLink,
} from '@/lib/navigation'

/** The pages of the area someone is in. The sidebar shows these on wider screens. */
export function MobileAreaPages({
  menu,
  current,
  renderLink = plainLink,
}: {
  menu: Array<MenuArea>
  current: MenuPlace | null
  renderLink?: RenderLink
}) {
  const area = menu.find((item) => item.id === current?.area)
  if (!area || area.pages.length < 2) return null
  return (
    <nav
      aria-label={`${area.label} pages`}
      className="flex shrink-0 gap-1 overflow-x-auto border-b border-line bg-card px-3 [scrollbar-width:none] lg:hidden"
    >
      {area.pages.map((page) => {
        const on = current?.page === page.to
        return (
          <React.Fragment key={page.to}>
            {renderLink({
              to: page.to,
              'aria-current': on ? 'page' : undefined,
              className: cn(
                'flex h-11 shrink-0 items-center border-b-2 border-transparent px-2 text-[13px] text-text-3',
                on && 'border-primary text-foreground',
              ),
              children: page.label,
            })}
          </React.Fragment>
        )
      })}
    </nav>
  )
}

/** The areas, along the bottom of a phone. */
export function MobileTabBar<TId extends string>({
  menu,
  current,
  badges = {},
  renderLink = plainLink,
}: {
  menu: Array<MenuArea<TId>>
  current: MenuPlace<TId> | null
  badges?: MenuBadges<TId>
  renderLink?: RenderLink
}) {
  return (
    <nav
      aria-label="Mobile navigation"
      className="grid h-16 shrink-0 auto-cols-fr grid-flow-col border-t border-line bg-card pb-[env(safe-area-inset-bottom)] lg:hidden"
    >
      {menu.map((area) => {
        const first = area.pages[0]
        if (!first) return null
        const on = current?.area === area.id
        const badge = ofWholeArea(badges[area.id])
        return (
          <React.Fragment key={area.id}>
            {renderLink({
              to: first.to,
              'aria-current': on ? 'page' : undefined,
              className: cn(
                'relative flex flex-col items-center justify-center gap-1 text-xs text-muted-foreground hover:text-foreground',
                on && 'text-link hover:text-link',
              ),
              children: (
                <>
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
                  {badge ? (
                    <span className="sr-only">, {badge.says}</span>
                  ) : null}
                </>
              ),
            })}
          </React.Fragment>
        )
      })}
    </nav>
  )
}
