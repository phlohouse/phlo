/** What stands around every page: the menu, the panel with the page, and a phone's bars. */
import { cn } from '@/lib/utils'
import type * as React from 'react'

/** The menu stands beside the panel. Phones have the bars above and below it instead. */
export function AppFrame({
  sidebar,
  top,
  foot,
  bottom,
  beside,
  covered = false,
  children,
}: {
  sidebar: React.ReactNode
  /** Above the panel on phones. Its parts hide themselves on wider screens. */
  top?: React.ReactNode
  /** In the panel, below whatever page is open. */
  foot?: React.ReactNode
  /** Below the panel on phones, such as `MobileTabBar`. */
  bottom?: React.ReactNode
  /** On the other side of the panel. */
  beside?: React.ReactNode
  /** What is beside the panel takes its place. The page stays, so that what runs in it goes on. */
  covered?: boolean
  children: React.ReactNode
}) {
  return (
    <div className="flex h-dvh overflow-hidden bg-background">
      <a
        href="#main-content"
        className="fixed top-2 left-2 z-[100] -translate-y-16 rounded-md bg-card px-4 py-2 font-medium text-foreground focus:translate-y-0 focus:shadow-dialog focus:outline-2 focus:outline-offset-2 focus:outline-ring"
      >
        Skip to main content
      </a>
      <div className="hidden lg:flex">{sidebar}</div>
      <div className={cn('flex min-w-0 flex-1 flex-col', covered && 'hidden')}>
        {top}
        <main
          id={covered ? undefined : 'main-content'}
          tabIndex={-1}
          className="flex min-h-0 flex-1 flex-col overflow-hidden bg-card outline-none lg:my-2 lg:mr-2 lg:rounded-xl lg:border lg:border-border-card"
        >
          {children}
          {covered ? null : foot}
        </main>
        {bottom}
      </div>
      {beside}
    </div>
  )
}
