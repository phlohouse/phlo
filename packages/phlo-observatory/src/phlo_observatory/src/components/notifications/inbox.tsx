/** The list behind the bell: loads that fail, alerts, and what happened to problems. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { BellIcon, RefreshCwIcon } from 'lucide-react'
import {
  getNotifications,
  markNotificationsRead,
} from '@/lib/data/api/notifications'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { useChosenDomains } from '@/lib/domains'
import { useRead } from '@/lib/use-read'
import { getAlerts, getHostJobs } from '@/lib/data/api/host'
import { AlertsDialog } from '@/components/host/alerts'
import {
  DesktopChoice,
  DesktopNotices,
} from '@/components/notifications/desktop'
import { NotificationRow } from '@/components/notifications/row'
import { Badge } from '@/components/ui/badge'
import { Heading } from '@/components/ui/heading'
import { Said } from '@/components/ui/notice'
import { CheckLine } from '@/components/ui/checkbox'
import type {
  NotificationPage,
  NotificationView,
} from '@/lib/data/api/notifications'

const views: Array<{ value: NotificationView; label: string }> = [
  { value: 'for_you', label: 'For you' },
  { value: 'watching', label: 'Watching' },
  { value: 'all', label: 'All' },
]

/** `domains` only says something when there are some. */
const asked = (domains: Array<string>) =>
  domains.length ? { domains: domains.slice(0, 100) } : {}

function useNotificationInbox(env: string) {
  const domains = useChosenDomains(env)
  const [view, setView] = React.useState<NotificationView>('for_you')
  const [unreadOnly, setUnreadOnly] = React.useState(false)
  const [cursors, setCursors] = React.useState<Array<string>>([])
  const after = cursors.at(-1)
  const [page, setPage] = React.useState<NotificationPage>()
  const [error, setError] = React.useState<string>()
  const [pending, setPending] = React.useState(false)
  const [revision, setRevision] = React.useState(0)
  const mounted = React.useRef(true)
  React.useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
    }
  }, [])
  React.useEffect(() => {
    let active = true
    setPending(true)
    setError(undefined)
    setPage(undefined)
    void getNotifications({
      data: {
        env,
        view,
        ...(after ? { after } : {}),
        ...(unreadOnly ? { unread_only: true } : {}),
        ...asked(domains),
      },
    })
      .then((value) => {
        if (active) setPage(value)
      })
      .catch((caught: unknown) => {
        if (active)
          setError(
            caught instanceof Error
              ? caught.message
              : 'Notifications unavailable.',
          )
      })
      .finally(() => {
        if (active) setPending(false)
      })
    return () => {
      active = false
    }
  }, [env, view, revision, after, unreadOnly, domains])
  async function mark(ids: Array<string>) {
    if (!ids.length || pending) return
    setPending(true)
    setError(undefined)
    try {
      const result = await markNotificationsRead({
        data: { env, eventIds: ids },
      })
      if (mounted.current)
        setPage((current) =>
          current
            ? {
                ...current,
                items: current.items
                  .map((item) =>
                    result.event_ids.includes(item.id)
                      ? { ...item, read: true }
                      : item,
                  )
                  .filter((item) => !unreadOnly || !item.read),
                unread: current.items.filter(
                  (item) => !item.read && !result.event_ids.includes(item.id),
                ).length,
              }
            : current,
        )
    } catch (caught) {
      if (mounted.current)
        setError(
          caught instanceof Error
            ? caught.message
            : 'Could not mark notifications read.',
        )
    } finally {
      if (mounted.current) setPending(false)
    }
  }
  return {
    view,
    setView: (next: NotificationView) => {
      setCursors([])
      setView(next)
    },
    unreadOnly,
    setUnreadOnly: (next: boolean) => {
      setCursors([])
      setUnreadOnly(next)
    },
    hasPrevious: cursors.length > 0,
    previous: () => setCursors((items) => items.slice(0, -1)),
    next: () => {
      if (page?.next_cursor)
        setCursors((items) => [...items, page.next_cursor!])
    },
    page,
    error,
    pending,
    refresh: () => {
      setCursors([])
      setRevision((value) => value + 1)
    },
    mark,
  }
}

function NotificationList({
  page,
  view,
  error,
  env,
  pending,
  mark,
  onOpen,
}: {
  page?: NotificationPage
  view: NotificationView
  error?: string
  env: string
  pending: boolean
  mark: (ids: Array<string>) => Promise<void>
  onOpen: () => void
}) {
  return (
    <>
      {page && !page.loads_known ? (
        <Said tone="warn" className="border-b border-line-soft px-5 py-3">
          phlo could not read the runs, so failed loads may be missing here.
        </Said>
      ) : null}
      {page?.items.length ? (
        <ul className="m-0 list-none p-0">
          {page.items.map((item) => (
            <NotificationRow
              key={item.id}
              item={item}
              env={env}
              now={page.observed_at}
              pending={pending}
              onRead={() => void mark([item.id])}
              onOpen={onOpen}
            />
          ))}
        </ul>
      ) : page?.loads_known && !error ? (
        <div className="space-y-2 p-5">
          <Heading level={3}>
            No notifications{' '}
            {view === 'for_you'
              ? 'for you'
              : view === 'watching'
                ? 'from problems that you follow'
                : 'in this environment'}
          </Heading>
          <p className="m-0 text-[13px] leading-relaxed text-muted-foreground">
            {view === 'for_you'
              ? 'What goes wrong shows here: for your tables, or for all of them if you own none and chose no domains on Home. So does what happens to a problem that you are on or follow.'
              : view === 'watching'
                ? 'Choose “Tell me when it’s over” on a problem, and what happens to it shows here.'
                : 'Nothing went wrong, and nobody did anything about a problem that you may see.'}
          </p>
        </div>
      ) : null}
    </>
  )
}

/** What does not show here yet, for someone who can change that, and this browser's own ones. */
function MoreNews({
  env,
  onAlerts,
  onOpen,
}: {
  env: string
  onAlerts: () => void
  onOpen: () => void
}) {
  // Only an admin gets an answer.
  const alerts = useRead(['home-alerts', env], () =>
    getAlerts({ data: { env } }),
  ).value
  return (
    <div className="mb-3 flex flex-col gap-3 text-foreground">
      {alerts && !alerts.observatory && !alerts.by_hand ? (
        <div className="flex flex-col items-start gap-2">
          <p className="m-0 text-[13px]">
            Broken checks, loads of an unusual size, missing files, failed
            backups and services that are down do not show here yet.
          </p>
          <Button variant="outline" size="sm" onClick={onAlerts}>
            Show them here
          </Button>
        </div>
      ) : null}
      <DesktopChoice env={env} />
      {alerts?.on ? (
        <Link
          to="/settings"
          search={{ env, show: 'alerts' }}
          className="self-start"
          onClick={onOpen}
        >
          Change where alerts go
        </Link>
      ) : null}
    </div>
  )
}

function InboxBody({
  env,
  onOpen,
  onAlerts,
}: {
  env: string
  onOpen: () => void
  onAlerts: () => void
}) {
  const {
    view,
    setView,
    page,
    error,
    pending,
    refresh,
    mark,
    unreadOnly,
    setUnreadOnly,
    hasPrevious,
    previous,
    next,
  } = useNotificationInbox(env)
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-4 py-2">
        <div
          role="group"
          aria-label="Notification filter"
          className="flex gap-1"
        >
          {views.map((item) => (
            <Button
              variant="chip"
              key={item.value}
              aria-pressed={view === item.value}
              disabled={pending}
              onClick={() => setView(item.value)}
            >
              {item.label}
            </Button>
          ))}
        </div>
        <CheckLine
          checked={unreadOnly}
          disabled={pending}
          onCheckedChange={(on) => setUnreadOnly(on)}
        >
          Unread only
        </CheckLine>
        <Button
          variant="link"
          disabled={pending || !page?.unread}
          onClick={() =>
            void mark(
              page?.items.filter((item) => !item.read).map((item) => item.id) ??
                [],
            )
          }
          className="ml-auto"
        >
          Mark all read
        </Button>
      </div>
      <div className="flex items-center justify-between border-b border-line-soft px-5 py-2">
        <span className="text-xs text-muted-foreground">
          {page
            ? `${page.unread} unread in this list`
            : 'Loading notifications…'}
        </span>
        <Button
          size="icon-sm"
          variant="ghost"
          aria-label="Refresh notifications"
          disabled={pending}
          onClick={refresh}
        >
          <RefreshCwIcon className="size-3.5" />
        </Button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {error ? (
          <Said tone="bad" as="div" className="space-y-3 p-5">
            <p className="m-0 text-[13px] text-bad-text">{error}</p>
            <Button variant="outline" size="sm" onClick={refresh}>
              Retry
            </Button>
          </Said>
        ) : null}
        {pending && !page ? (
          <Said className="p-5">Reading what happened…</Said>
        ) : null}
        <NotificationList
          page={page}
          view={view}
          error={error}
          env={env}
          pending={pending}
          mark={mark}
          onOpen={onOpen}
        />
      </div>
      <footer className="space-y-1 border-t border-line px-5 py-4 text-xs leading-relaxed text-muted-foreground">
        <div className="mb-3 flex items-center justify-between gap-3">
          <Button
            variant="outline"
            size="sm"
            disabled={pending || !hasPrevious}
            onClick={previous}
          >
            Newer activity
          </Button>
          <Button
            variant="outline"
            size="sm"
            disabled={pending || !page?.next_cursor}
            onClick={next}
          >
            Older activity
          </Button>
        </div>
        <MoreNews env={env} onAlerts={onAlerts} onOpen={onOpen} />
        <p className="m-0">
          Failed loads and alerts of the last 7 days in {env}, and what people
          did about problems in the last 30. Only you see what you have read.
        </p>
        <p className="m-0">
          {page?.truncated
            ? page.next_cursor
              ? 'There is more on the next page.'
              : 'There is more than this list can show.'
            : 'The newest 100 that you may see.'}{' '}
          “Mark all read” is about this list.
        </p>
      </footer>
    </>
  )
}

function ShowAlertsHere({
  env,
  onClose,
}: {
  env: string
  onClose: () => void
}) {
  const alerts = useRead(['home-alerts', env], () =>
    getAlerts({ data: { env } }),
  ).value
  const host = useRead(['helper', env], () => getHostJobs({ data: { env } }))
  // Until it is known, the dialog would say that nothing can be done from here.
  return host.pending ? null : (
    <AlertsDialog
      env={env}
      does="on"
      alerts={alerts}
      helperRuns={host.value?.helper.running ?? false}
      onClose={onClose}
    />
  )
}

export function NotificationsButton({
  env,
  tells = false,
}: {
  env: string
  /** This bell also brings the browser's own notifications. There is one of these. */
  tells?: boolean
}) {
  const [asking, setAsking] = React.useState(false)
  const [open, setOpen] = React.useState(false)
  // Asks again once someone closes the list, because they may have read some.
  const [looked, setLooked] = React.useState(0)
  const domains = useChosenDomains(env)
  const news = useRead(
    ['unread', env, domains, looked],
    () =>
      getNotifications({
        data: { env, limit: 1, unread_only: true, ...asked(domains) },
      }),
    true,
    { every: 60_000 },
  )
  const unread = Boolean(news.value?.items.length)
  const show = (next: boolean) => {
    setOpen(next)
    if (!next) setLooked((times) => times + 1)
  }
  return (
    <>
      <Button
        variant="outline"
        size="icon"
        aria-label={unread ? 'Notifications, some unread' : 'Notifications'}
        data-check="notifications"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => show(true)}
        className="relative size-9"
      >
        <BellIcon className="size-4" />
        {unread ? (
          <span
            aria-hidden
            className="absolute top-1.5 right-1.5 size-2 rounded-full bg-bad"
          />
        ) : null}
      </Button>
      <Dialog open={open} onOpenChange={show}>
        <DialogContent className="top-0 left-0 h-dvh max-h-none w-full max-w-none translate-x-0 translate-y-0 rounded-none border-r border-line lg:top-2 lg:left-(--menu-width) lg:h-[calc(100dvh-1rem)] lg:w-[450px] lg:max-w-[calc(100vw-var(--menu-width)-8px)] lg:rounded-xl">
          <DialogHeader className="px-5 pt-4 pb-3">
            <DialogTitle className="flex items-center gap-2 text-[13px]">
              <BellIcon className="size-4 text-muted-foreground" />
              Notifications<Badge variant="outline">{env}</Badge>
            </DialogTitle>
          </DialogHeader>
          <InboxBody
            key={env}
            env={env}
            onOpen={() => show(false)}
            onAlerts={() => {
              show(false)
              setAsking(true)
            }}
          />
        </DialogContent>
      </Dialog>
      {asking ? (
        <ShowAlertsHere env={env} onClose={() => setAsking(false)} />
      ) : null}
      {tells ? <DesktopNotices env={env} onMany={() => show(true)} /> : null}
    </>
  )
}
