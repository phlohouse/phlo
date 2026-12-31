/** What a page shows while there is nothing to show: empty, loading or not there. */
import * as React from 'react'
import { CircleCheckIcon, HourglassIcon, SearchXIcon } from 'lucide-react'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
import { Skeleton } from '@/components/ui/separator'
import { cn } from '@/lib/utils'

/** Empty state: say what's fine, and when it was last checked. */
export function EmptyState({
  title,
  children,
  icon,
  action,
  className,
}: {
  title: React.ReactNode
  children?: React.ReactNode
  icon?: React.ReactNode
  action?: React.ReactNode
  className?: string
}) {
  return (
    <div
      className={cn(
        'flex flex-col items-center gap-2 rounded-[10px] bg-sunken px-5 py-6 text-center',
        className,
      )}
    >
      <span className="inline-flex size-[22px] items-center justify-center rounded-md bg-soft text-muted-foreground">
        {icon ?? <CircleCheckIcon className="size-3" />}
      </span>
      <div className="text-[13px] font-medium">{title}</div>
      {children ? (
        <div className="max-w-[90ch] text-[12.5px] text-muted-foreground">
          {children}
        </div>
      ) : null}
      {action ? <div className="text-[13px]">{action}</div> : null}
    </div>
  )
}

/** Said when a page takes long, so that waiting does not look like a page that broke. */
function SlowNote() {
  const [slow, setSlow] = React.useState(false)
  React.useEffect(() => {
    const timer = setTimeout(() => setSlow(true), 5_000)
    return () => clearTimeout(timer)
  }, [])
  return slow ? (
    <Notice tone="info" className="flex items-center gap-2.5">
      <HourglassIcon className="size-4 shrink-0" aria-hidden />
      This is slower than usual. You can carry on: the menu still works.
    </Notice>
  ) : null
}

/** Skeleton that keeps the page layout while data loads, so nothing jumps. */
export function PageSkeleton() {
  return (
    <div
      className="flex flex-1 flex-col gap-4 p-4"
      role="status"
      aria-live="polite"
      aria-busy="true"
      aria-label="Loading"
    >
      <div className="grid grid-cols-2 gap-4 @two/page:grid-cols-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <div
            key={i}
            className="flex flex-col gap-2 rounded-xl border border-border-card p-4"
          >
            <Skeleton className="h-3 w-24" />
            <Skeleton className="h-7 w-20" />
          </div>
        ))}
      </div>
      <div className="flex flex-col gap-3 rounded-xl border border-border-card p-4">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton
            key={i}
            className="h-4"
            style={{ width: `${90 - i * 8}%` }}
          />
        ))}
      </div>
      <SlowNote />
    </div>
  )
}

/** Says that an address leads to nothing, and where to look instead. */
export function Missing({
  title,
  action,
  children,
}: {
  title: string
  action: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <div className="flex flex-1 items-center justify-center p-8">
      <Heading level={1} className="sr-only" data-check="page-problem">
        {title}
      </Heading>
      <EmptyState
        title={title}
        icon={<SearchXIcon className="size-3" />}
        action={action}
      >
        {children}
      </EmptyState>
    </div>
  )
}
