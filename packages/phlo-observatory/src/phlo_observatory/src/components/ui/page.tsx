/** Provides page headers and bodies. */
import * as React from 'react'
import { ChevronRightIcon } from 'lucide-react'
import { Heading } from '@/components/ui/heading'
import { cn } from '@/lib/utils'
import { ActionGroup } from '@/components/ui/action-group'

export type Crumb = { label: string; to: string }
const crumbClass =
  'text-[13px] whitespace-nowrap text-muted-foreground hover:text-foreground'

/**
 * The 42px bar at the top of the main panel. On phones it wraps: title first, actions below.
 * Usage: <PageHeader crumbs={[{ label: 'Runs', to: '/runs' }]} title="…" meta="…" actions={…} renderLink={…} />
 */
export function PageHeader<TCrumb extends Crumb>({
  title,
  meta,
  views,
  crumbs,
  actions,
  renderLink,
  className,
}: {
  title: React.ReactNode
  meta?: React.ReactNode
  /** Narrows the page, or picks what it shows. */
  views?: React.ReactNode
  /** The pages above this one. */
  crumbs?: Array<TCrumb>
  actions?: React.ReactNode
  /** Draws a crumb with the router of the app. Without it, a crumb is a plain link. */
  renderLink?: (link: {
    crumb: TCrumb
    to: string
    className: string
    children: string
  }) => React.ReactNode
  className?: string
}) {
  return (
    <header
      className={cn(
        'flex min-h-[42px] shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-line px-3 py-2 @two/page:flex-nowrap @two/page:py-0',
        className,
      )}
    >
      <div className="flex min-w-0 items-center gap-2.5">
        {crumbs?.map((c) => (
          <React.Fragment key={c.to}>
            {renderLink ? (
              renderLink({
                crumb: c,
                to: c.to,
                className: crumbClass,
                children: c.label,
              })
            ) : (
              <a href={c.to} className={crumbClass}>
                {c.label}
              </a>
            )}
            <ChevronRightIcon
              className="size-3 shrink-0 text-faint"
              aria-hidden
            />
          </React.Fragment>
        ))}
        <Heading level={1} className="truncate">
          {title}
        </Heading>
      </div>
      {views}
      {meta ? (
        <span className="hidden shrink-[99] truncate text-[13px] text-muted-foreground @two/page:inline">
          {meta}
        </span>
      ) : null}
      {actions ? (
        <ActionGroup className="ml-auto py-1" controlsClassName="gap-1.5">
          {actions}
        </ActionGroup>
      ) : null}
    </header>
  )
}

/** Scrolling body of a page. */
export function PageBody({ className, ...props }: React.ComponentProps<'div'>) {
  return (
    <div
      className={cn(
        'flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-3 @two/page:p-4',
        className,
      )}
      {...props}
    />
  )
}

export function Meta({ className, ...props }: React.ComponentProps<'span'>) {
  return (
    <span
      className={cn('text-[13px] text-muted-foreground', className)}
      {...props}
    />
  )
}
