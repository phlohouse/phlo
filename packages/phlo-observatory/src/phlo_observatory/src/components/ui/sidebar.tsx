/** The menu beside the pages: areas, with the pages of the one that someone is in. */
import * as React from 'react'
import { badgeTones, ofWholeArea, plainLink } from '@/lib/navigation'
import { cn } from '@/lib/utils'
import { Heading } from '@/components/ui/heading'
import { StateMark } from '@/components/ui/marks'
import { ResizeLine } from '@/components/ui/resize'
import type {
  MenuArea,
  MenuBadge,
  MenuBadges,
  MenuPlace,
  RenderLink,
} from '@/lib/navigation'

function CountBadge({ count, tone, says }: Omit<MenuBadge, 'page'>) {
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
/** How a line below the areas looks, such as one in a `SidebarSection`. */
export const sidebarLineClass =
  'flex h-[30px] items-center gap-2 rounded-[7px] px-2.5 text-[13px] text-text-2 hover:bg-nav-hover hover:text-foreground'
const onCls = 'bg-nav-on text-foreground hover:bg-nav-on'

function Area({
  area,
  current,
  badges,
  renderLink,
}: {
  area: MenuArea
  current: MenuPlace | null
  badges: Array<MenuBadge>
  renderLink: RenderLink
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
      {renderLink({
        to: first.to,
        'aria-current': here && alone ? 'page' : undefined,
        className: cn(
          rowCls,
          here && alone && onCls,
          here && 'text-foreground',
        ),
        children: (
          <>
            <area.Icon className="size-4 shrink-0" strokeWidth={1.7} />
            {area.label}
            <span className="ml-auto flex items-center">
              {going ? <CountBadge {...going} /> : null}
              {needed ? <CountBadge {...needed} /> : null}
            </span>
          </>
        ),
      })}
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
                {renderLink({
                  to: page.to,
                  'aria-current': on ? 'page' : undefined,
                  className: cn(sidebarLineClass, on && onCls),
                  children: (
                    <>
                      <span className="min-w-0 truncate">{page.label}</span>
                      <span className="ml-auto flex items-center">
                        {about.map(({ page: _page, ...badge }) => (
                          <CountBadge key={badge.tone} {...badge} />
                        ))}
                      </span>
                    </>
                  ),
                })}
              </li>
            )
          })}
        </ul>
      ) : null}
    </li>
  )
}

/** Lines of their own below the areas, such as what someone opened last. */
export function SidebarSection({
  title,
  children,
  ...props
}: { title: React.ReactNode } & Omit<
  React.ComponentProps<'section'>,
  'title'
>) {
  const id = React.useId()
  return (
    <section aria-labelledby={id} {...props}>
      <Heading level={2} size="label" id={id} className="px-2.5 pb-1">
        {title}
      </Heading>
      {children}
    </section>
  )
}

/** Who is signed in, for the end of the menu. */
export function SidebarPerson({
  name,
  title,
  detail,
  actions,
}: {
  name: string
  title?: string
  /** Below the name, such as what they may do. Text alone is set in the small quiet type. */
  detail?: React.ReactNode
  actions?: React.ReactNode
}) {
  return (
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
        <div className="truncate" title={title}>
          {name}
        </div>
        {typeof detail === 'string' ? (
          <div className="text-xs text-muted-foreground">{detail}</div>
        ) : (
          detail
        )}
      </div>
      {actions}
    </div>
  )
}

/** Its width can be dragged, and is kept in this browser. */
export function Sidebar<TId extends string>({
  menu,
  current,
  badges = {},
  renderLink = plainLink,
  top,
  children,
  bottom,
  ...props
}: {
  menu: Array<MenuArea<TId>>
  /** From `currentPage`. */
  current: MenuPlace<TId> | null
  badges?: MenuBadges<TId>
  renderLink?: RenderLink
  /** The name of the app, and what is always at hand. */
  top?: React.ReactNode
  /** Below the areas. It scrolls with them. */
  children?: React.ReactNode
  bottom?: React.ReactNode
} & Omit<React.ComponentProps<'nav'>, 'children'>) {
  return (
    <nav
      aria-label="Primary navigation"
      {...props}
      className={cn(
        'relative flex h-full w-(--menu-width) shrink-0 flex-col gap-3 px-2.5 py-3',
        props.className,
      )}
    >
      {top}
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto">
        <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
          {menu.map((area) => (
            <Area
              key={area.id}
              area={area}
              current={current}
              badges={badges[area.id] ?? []}
              renderLink={renderLink}
            />
          ))}
        </ul>
        {children}
      </div>
      {bottom ? (
        <div className="flex flex-col gap-2.5 border-t border-border px-2.5 pt-3 pb-1">
          {bottom}
        </div>
      ) : null}
      <ResizeLine
        name="menu"
        label="Width of the menu"
        sizes="from-right-edge"
        className="block translate-x-[0.5px]"
      />
    </nav>
  )
}
