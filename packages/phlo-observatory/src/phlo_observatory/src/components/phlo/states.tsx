/** Provides the not-found and route-error states, beside the shared ones. */
import * as React from 'react'
import { Link, useRouter, useRouterState } from '@tanstack/react-router'
import { TriangleAlertIcon } from 'lucide-react'
import { AwayPage } from '@/components/phlo/away'
import { CommandsIn } from '@/components/activity/command-line'
import { Button } from '@/components/ui/button'
import { isAway } from '@/lib/data/api/client'
import { keepRole, keptRole } from '@/lib/data/api/role'
import { Notice, Said } from '@/components/ui/notice'
import { EmptyState, Missing, PageSkeleton } from '@/components/ui/states'
import type { ErrorComponentProps } from '@tanstack/react-router'

export { EmptyState, Missing, PageSkeleton }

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
