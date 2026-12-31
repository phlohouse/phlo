/** What a menu holds: areas with pages, and what needs attention in each. */
import * as React from 'react'

export type MenuPage<TAddress extends string = string> = {
  label: string
  to: TAddress
  /** Pages that are not in the menu themselves but belong under this one. */
  covers?: Array<string>
}

export type MenuArea<
  TId extends string = string,
  TPage extends MenuPage = MenuPage,
> = {
  id: TId
  label: string
  Icon: React.ComponentType<{ className?: string; strokeWidth?: number }>
  /** The area leads to the first of these. */
  pages: Array<TPage>
  /** Pages that belong to the area, and to none of its pages in the menu. */
  covers?: string
}

/** What needs someone's attention in an area, or runs, how many, and the page that shows it. */
export type MenuBadge = {
  count: number
  tone: 'bad' | 'warn' | 'now'
  says: string
  page: string
}
/** Only what is so now, so an area that is fine and quiet has none. */
export type MenuBadges<TId extends string = string> = Partial<
  Record<TId, Array<MenuBadge>>
>

/** Where someone is in the menu. */
export type MenuPlace<TId extends string = string> = { area: TId; page: string }

/** Draws a link to a page with whatever router an app has. */
export type RenderLink = (link: {
  to: string
  className: string
  'aria-current'?: 'page'
  children: React.ReactNode
}) => React.ReactNode

/** A link in an app without a router. */
export const plainLink: RenderLink = ({ to, children, ...link }) =>
  React.createElement('a', { href: to, ...link }, children)

const under = (pathname: string, path: string) =>
  path === '/'
    ? pathname === '/'
    : pathname === path || pathname.startsWith(`${path}/`)

/** Where someone is in the menu: the page whose address fits best, and its area. */
export function currentPage<TId extends string>(
  menu: Array<MenuArea<TId>>,
  pathname: string,
): MenuPlace<TId> | null {
  let best: (MenuPlace<TId> & { fit: number }) | null = null
  for (const area of menu)
    for (const page of area.pages) {
      for (const path of [page.to, ...(page.covers ?? [])]) {
        if (under(pathname, path) && path.length > (best?.fit ?? 0))
          best = { area: area.id, page: page.to, fit: path.length }
      }
    }
  if (best) return { area: best.area, page: best.page }
  const around = menu.find(({ covers }) => covers && under(pathname, covers))
  return around ? { area: around.id, page: '' } : null
}

/** One number for all that needs someone in an area. */
export const ofWholeArea = (all: Array<MenuBadge> = []) => {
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
