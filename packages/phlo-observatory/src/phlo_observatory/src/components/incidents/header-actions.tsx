/** Renders acknowledgement, subscription, and resolution actions for an incident. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { BellIcon, BellOffIcon, EllipsisIcon, LinkIcon } from 'lucide-react'
import { getIncidentSubscription } from '@/lib/data/api/notifications'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/menu'
import { Textarea } from '@/components/ui/input'
import {
  clearIncidentOperationKey,
  incidentOperationKey,
  resolveIncident,
  setIncidentSubscription,
  updateIncident,
} from '@/lib/data/api/incidents'
import { Said } from '@/components/ui/notice'
import { Labelled } from '@/components/ui/field'
import type { IncidentRecord } from '@/lib/data/api/incidents'

export function IncidentActions({
  env,
  incident,
}: {
  env: string
  incident: IncidentRecord
}) {
  const router = useRouter()
  const [subscribed, setSubscribed] = React.useState<boolean>()
  const [pending, setPending] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const [comment, setComment] = React.useState('')
  const [reopen, setReopen] = React.useState(false)
  const [resolving, setResolving] = React.useState(false)
  const [copied, setCopied] = React.useState(false)
  const [subscriptionLoading, setSubscriptionLoading] = React.useState(true)
  React.useEffect(() => {
    let active = true
    setSubscribed(undefined)
    setSubscriptionLoading(true)
    void getIncidentSubscription({ data: { env, id: incident.id } })
      .then((result) => {
        if (active) setSubscribed(result.subscribed)
      })
      .catch((caught: unknown) => {
        if (active)
          setError(
            caught instanceof Error
              ? caught.message
              : 'phlo could not see if you follow it.',
          )
      })
      .finally(() => {
        if (active) setSubscriptionLoading(false)
      })
    return () => {
      active = false
    }
  }, [env, incident.id])
  async function run(action: () => Promise<unknown>) {
    setPending(true)
    setError(undefined)
    try {
      await action()
      await router.invalidate()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'That did not work.')
    } finally {
      setPending(false)
    }
  }
  const updateStatus = (status: 'open' | 'acknowledged') =>
    run(() =>
      updateIncident({
        data: {
          env,
          id: incident.id,
          version: incident.version,
          idempotency_key: incidentOperationKey(
            env,
            incident.id,
            'status',
            `${incident.version}:${status}`,
          ),
          update: { status },
        },
      }),
    )
  return (
    <>
      <Button
        variant="outline"
        disabled={pending || subscriptionLoading}
        aria-pressed={subscribed}
        onClick={() =>
          run(async () => {
            if (subscribed === undefined) {
              setSubscribed(
                (
                  await getIncidentSubscription({
                    data: { env, id: incident.id },
                  })
                ).subscribed,
              )
              return
            }
            const next = subscribed !== true
            const result = await setIncidentSubscription({
              data: {
                env,
                id: incident.id,
                subscribed: next,
                idempotency_key: incidentOperationKey(
                  env,
                  incident.id,
                  'subscription',
                  String(next),
                ),
              },
            })
            clearIncidentOperationKey(
              env,
              incident.id,
              'subscription',
              String(next),
            )
            setSubscribed(result.subscribed)
          })
        }
      >
        {subscribed ? <BellIcon /> : <BellOffIcon />}
        {subscribed === undefined && !subscriptionLoading
          ? 'Try again'
          : subscribed
            ? 'Following'
            : 'Follow'}
      </Button>
      {incident.status === 'open' ? (
        <Button disabled={pending} onClick={() => updateStatus('acknowledged')}>
          Acknowledge
        </Button>
      ) : null}
      {incident.status === 'resolved' ? (
        <Popover open={reopen} onOpenChange={setReopen}>
          <PopoverTrigger
            render={<Button variant="outline" disabled={pending} />}
          >
            Reopen
          </PopoverTrigger>
          <PopoverContent
            align="end"
            className="flex w-[300px] flex-col gap-3 p-4"
          >
            <div className="text-[13px] font-medium">Open it again?</div>
            <p className="m-0 text-[13px] leading-snug text-muted-foreground">
              It goes back to Open. Everything that was written stays with it.
            </p>
            <div className="flex justify-end gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => setReopen(false)}
              >
                Cancel
              </Button>
              <Button
                size="sm"
                disabled={pending}
                onClick={() => {
                  setReopen(false)
                  updateStatus('open')
                }}
              >
                Reopen
              </Button>
            </div>
          </PopoverContent>
        </Popover>
      ) : null}
      <DropdownMenu>
        <DropdownMenuTrigger
          aria-label="More actions"
          className="inline-flex size-8 cursor-pointer items-center justify-center rounded-lg border border-border bg-raised text-text-3 hover:bg-soft lg:size-7"
        >
          <EllipsisIcon className="size-4" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          <DropdownMenuItem
            onClick={() => {
              void navigator.clipboard.writeText(
                // This page can be beside the one of the browser's address.
                `${window.location.origin}${router.state.location.href}`,
              )
              setCopied(true)
            }}
          >
            <LinkIcon className="size-3.5" />{' '}
            {copied ? 'Link copied' : 'Copy link'}
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      {incident.status === 'acknowledged' ? (
        <Popover
          open={resolving}
          onOpenChange={(open) => {
            setResolving(open)
            setError(undefined)
          }}
        >
          <PopoverTrigger render={<Button disabled={pending} />}>
            Resolve…
          </PopoverTrigger>
          <PopoverContent
            align="end"
            className="flex w-[340px] flex-col gap-3 p-4"
          >
            <Labelled label="How was it resolved?">
              <Textarea
                rows={3}
                value={comment}
                onChange={(event) => setComment(event.target.value)}
              />
            </Labelled>
            <p className="m-0 text-xs text-muted-foreground">
              You sign this with your name. If your project asks for a second
              sign-in step, do that first.
            </p>
            {error ? <Said tone="bad">{error}</Said> : null}
            <Button
              disabled={!comment.trim() || pending}
              onClick={() =>
                run(async () => {
                  await resolveIncident({
                    data: {
                      env,
                      id: incident.id,
                      version: incident.version,
                      comment,
                      idempotency_key: incidentOperationKey(
                        env,
                        incident.id,
                        'resolve',
                        `${incident.version}:${comment.trim()}`,
                      ),
                    },
                  })
                  setResolving(false)
                  setComment('')
                })
              }
            >
              Sign and resolve
            </Button>
          </PopoverContent>
        </Popover>
      ) : null}
      {error && !resolving ? (
        <Said tone="bad" as="span" className="max-w-56">
          {error}
        </Said>
      ) : null}
    </>
  )
}
