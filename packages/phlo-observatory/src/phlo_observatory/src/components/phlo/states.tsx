/** Provides shared empty, loading, not-found, and route-error states. */
import * as React from 'react'
import { Link, useRouter, useRouterState } from '@tanstack/react-router'
import {
  CircleCheckIcon,
  HourglassIcon,
  SearchXIcon,
  TriangleAlertIcon,
} from 'lucide-react'
import { AwayPage } from '@/components/phlo/away'
import { CommandsIn } from '@/components/activity/command-line'
import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/separator'
import { cn } from '@/lib/utils'
import { isAway } from '@/lib/data/api/client'
import { keepRole, keptRole } from '@/lib/data/api/role'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import type { ErrorComponentProps } from '@tanstack/react-router'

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

export function NotFound() {
  const inAppShell = useRouterState({
    select: (state) => state.matches.some((match) => match.routeId === '/_app'),
  })
  const content = (
    <Missing
      title="There is no page here"
      action={<Link to="/">Go to Home</Link>}
    >
      The address is wrong, or the page has another name now.
    </Missing>
  )
  return inAppShell ? content : <main className="flex flex-1">{content}</main>
}

export function PanelUnavailable({
  title,
  message,
  status = 'unavailable',
}: {
  title: string
  message: string
  status?: string
}) {
  const router = useRouter()
  const [retrying, setRetrying] = React.useState(false)
  return (
    <Notice
      tone="warn"
      data-check="unread"
      className="grid justify-items-start gap-1.5 py-3"
    >
      <div className="font-medium first-letter:uppercase">
        {title} {status}
      </div>
      <p className="m-0 whitespace-pre-wrap">{message}</p>
      <CommandsIn text={message} />
      <Button
        data-check="check-again"
        variant="outline"
        size="sm"
        disabled={retrying}
        onClick={async () => {
          setRetrying(true)
          try {
            await router.invalidate()
          } finally {
            setRetrying(false)
          }
        }}
      >
        {retrying ? 'Checking…' : 'Check again'}
      </Button>
    </Notice>
  )
}

export function RouteError(props: ErrorComponentProps) {
  return isAway(props.error) ? <AwayPage /> : <BrokenPage {...props} />
}

function BrokenPage({ error, reset }: ErrorComponentProps) {
  const router = useRouter()
  // One role may do less than all of them, and the menu that changes it can be missing here.
  const [role, setRole] = React.useState<string | null>(null)
  React.useEffect(() => setRole(keptRole()), [])
  return (
    <div
      className="flex flex-1 items-center justify-center p-8"
      data-check="page-problem"
    >
      <div className="flex max-w-3xl flex-col gap-3 rounded-xl border border-bad-line bg-bad-wash p-5 text-bad-ink">
        <Said tone="bad" as="div">
          <div className="flex items-center gap-2 font-medium">
            <TriangleAlertIcon className="size-4" /> Couldn't load this page
          </div>
          <pre className="m-0 overflow-auto font-mono text-xs whitespace-pre-wrap">
            {error instanceof Error ? error.message : String(error)}
          </pre>
        </Said>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              reset()
              void router.invalidate()
            }}
          >
            Try again
          </Button>
          {role ? (
            <Button
              variant="outline"
              size="sm"
              title={`You are working as ${role}`}
              onClick={() => {
                keepRole(null)
                setRole(null)
                reset()
                void router.invalidate()
              }}
            >
              Use all my roles instead of {role}
            </Button>
          ) : null}
        </div>
      </div>
    </div>
  )
}
