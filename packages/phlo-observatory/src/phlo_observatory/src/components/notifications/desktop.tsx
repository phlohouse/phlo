/** Tells someone who looks at another window, with a notification of the browser itself. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { getNotifications } from '@/lib/data/api/notifications'
import { showDesktopNotice, useDesktopNotices } from '@/lib/desktop-notices'
import { newsSince } from '@/lib/news'
import { remember, useRemembered } from '@/lib/remembered'
import { useChosenDomains } from '@/lib/domains'
import { readAgain, useRead } from '@/lib/use-read'
import { counted } from '@/lib/words'
import { CheckLine } from '@/components/ui/checkbox'
import { useJobName } from '@/components/pipelines/job-name'
import { noticeLink, noticeWords } from '@/components/notifications/words'
import type { Env } from '@/lib/data/types'

const every = 60_000
const toldKey = (env: Env) => `phlo:told:${env}`
const asKeys = (kept: unknown) =>
  Array.isArray(kept) ? kept.filter((key) => typeof key === 'string') : null

/** Asks every minute, also while the tab is out of sight, and shows what is new. */
export function DesktopNotices({
  env,
  onMany,
}: {
  env: Env
  /** Opens the list, when several things happened at once. */
  onMany: () => void
}) {
  const { state } = useDesktopNotices()
  const on = state === 'on'
  const domains = useChosenDomains(env)
  const router = useRouter()
  const nameOf = useJobName()
  const told = useRemembered(toldKey(env), asKeys)
  const unread = useRead(
    ['news', env, domains],
    () =>
      getNotifications({
        data: {
          env,
          limit: 20,
          unread_only: true,
          hidden: document.hidden,
          ...(domains.length ? { domains: domains.slice(0, 100) } : {}),
        },
      }),
    on,
    { every, hidden: true },
  ).value
  const latest = React.useRef({ told, onMany, nameOf })
  latest.current = { told, onMany, nameOf }
  React.useEffect(() => {
    if (!on || !unread) return
    const { news, told: known } = newsSince(unread.items, latest.current.told)
    if (!latest.current.told || news.length) remember(toldKey(env), known)
    if (!news.length) return
    void readAgain('unread', env)
    if (news.length > 3) {
      showDesktopNotice(
        {
          id: `phlo:${env}:many`,
          title: `${counted(news.length, 'new notification')} from phlo`,
          body: news
            .map((item) => noticeWords(item, latest.current.nameOf).title)
            .join('\n'),
        },
        () => latest.current.onMany(),
      )
      return
    }
    for (const item of news)
      showDesktopNotice(
        {
          id: `phlo:${env}:${item.id}`,
          ...noticeWords(item, latest.current.nameOf),
        },
        () => {
          const leads = noticeLink(item, env)
          if (leads) void router.navigate(leads.link)
          else latest.current.onMany()
        },
      )
  }, [on, unread, env, router])
  return null
}

/** Turns them on for this browser, or says why that cannot be. */
export function DesktopChoice({ env }: { env: Env }) {
  const { state, turn } = useDesktopNotices()
  const id = React.useId()
  const why =
    state === 'refused'
      ? 'Your browser blocks notifications from this page. Allow them in its settings for this site first.'
      : state === 'no-way'
        ? 'Your browser only allows this at an https address or on the lakehouse’s own computer.'
        : 'You get one when something new comes in, for as long as Observatory is open in a tab.'
  return (
    <div className="flex flex-col gap-1">
      <CheckLine
        className="text-[13px]"
        aria-describedby={id}
        checked={state === 'on'}
        disabled={state === 'refused' || state === 'no-way'}
        onCheckedChange={(on) => {
          // From now on, not what there was the last time that they were on.
          if (on) remember(toldKey(env), null)
          void turn(on)
        }}
      >
        Also tell me with a notification of this browser
      </CheckLine>
      <p id={id} className="m-0 pl-[26px] text-xs text-muted-foreground">
        {why}
      </p>
    </div>
  )
}
