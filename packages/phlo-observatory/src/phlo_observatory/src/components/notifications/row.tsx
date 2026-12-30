/** One notification: loads that fail for one reason, an alert, or what happened to a problem. */
import { Link } from '@tanstack/react-router'
import { CheckIcon } from 'lucide-react'
import { useJobName } from '@/components/jobs/job-name'
import { isRetrying, isStanding, overWords } from '@/lib/reasons'
import { dayAndClock, useTimeZone, whenWords } from '@/lib/time'
import { counted } from '@/lib/words'
import { reasonStory } from '@/components/activity/reason'
import { noticeLink, problemNews } from '@/components/notifications/words'
import { Button } from '@/components/ui/button'
import { StateMark } from '@/components/ui/marks'
import type * as React from 'react'
import type {
  AlertItem,
  FailedLoadItem,
  NotificationItem,
  ProblemItem,
} from '@/lib/data/api/notifications'

type RowProps = {
  env: string
  /** When the list was read. */
  now: string
  pending: boolean
  onRead: () => void
  onOpen: () => void
}

export function NotificationRow({
  item,
  ...row
}: RowProps & { item: NotificationItem }) {
  switch (item.type) {
    case 'failed_load':
      return <FailedLoadRow item={item} {...row} />
    case 'alert':
      return <AlertRow item={item} {...row} />
    case 'problem':
      return <ProblemRow item={item} {...row} />
  }
}

function Row({
  read,
  mark,
  title,
  children,
  link,
  pending,
  onRead,
}: Pick<RowProps, 'pending' | 'onRead'> & {
  read: boolean
  mark: React.ReactNode
  title: React.ReactNode
  children: React.ReactNode
  link: React.ReactNode
}) {
  return (
    <li
      className={`relative flex items-start gap-3 border-b border-line-soft px-5 py-4 ${read ? '' : 'bg-raised/50'}`}
    >
      {!read ? (
        <span
          className="absolute top-6 left-2 size-1.5 rounded-full bg-link"
          role="img"
          aria-label="Unread"
        />
      ) : null}
      <span className="mt-[7px] flex shrink-0">{mark}</span>
      <div className="min-w-0 flex-1">
        <p className="m-0 text-[13px] leading-relaxed">{title}</p>
        {children}
        <div className="mt-2 flex items-center gap-3">
          {link}
          {!read ? (
            <Button
              variant="ghost"
              size="xs"
              disabled={pending}
              className={link ? undefined : '-ml-2'}
              onClick={onRead}
            >
              <CheckIcon className="size-3" />
              Mark read
            </Button>
          ) : null}
        </div>
      </div>
    </li>
  )
}

const small = 'mt-1 mb-0 text-xs leading-relaxed text-muted-foreground'

function NextPage({
  item,
  env,
  says,
  onOpen,
}: Pick<RowProps, 'env' | 'onOpen'> & {
  item: NotificationItem
  says?: string
}) {
  const leads = noticeLink(item, env)
  return leads ? (
    <Link {...leads.link} className="text-xs" onClick={onOpen}>
      {says ?? leads.says}
    </Link>
  ) : null
}

const alertTones: Record<
  string,
  React.ComponentProps<typeof StateMark>['tone']
> = { critical: 'bad', error: 'bad', warning: 'warn' }

function AlertRow({
  item,
  env,
  now,
  onOpen,
  ...row
}: RowProps & { item: AlertItem }) {
  const zone = useTimeZone()
  const place = item.domain ? `${item.domain}. ` : ''
  return (
    <Row
      read={item.read}
      mark={
        <StateMark
          tone={item.over_at ? 'ok' : (alertTones[item.severity] ?? 'none')}
        />
      }
      title={
        <span className="font-medium [overflow-wrap:anywhere]">
          {item.title}
        </span>
      }
      link={
        noticeLink(item, env) && (
          <NextPage item={item} env={env} onOpen={onOpen} />
        )
      }
      {...row}
    >
      <p className="mt-1 mb-0 line-clamp-6 text-xs leading-relaxed [overflow-wrap:anywhere] whitespace-pre-line">
        {item.over_at
          ? `All is well again since ${dayAndClock(item.over_at, zone)}.`
          : item.message}
      </p>
      <p className={small}>
        {item.times > 1
          ? `${place}${counted(item.times, 'time')} in 7 days, the last one ${whenWords(item.occurred_at, zone, now)}.`
          : `${place}${dayAndClock(item.occurred_at, zone)}.`}
      </p>
    </Row>
  )
}

function FailedLoadRow({
  item,
  env,
  now,
  onOpen,
  ...row
}: RowProps & { item: FailedLoadItem }) {
  const { reason, occurred_at: since, read } = item
  const nameOf = useJobName()
  const zone = useTimeZone()
  const standing = isStanding(reason)
  const tone = !standing
    ? reason.replaced_count
      ? 'warn'
      : 'ok'
    : isRetrying(reason)
      ? 'now'
      : 'bad'
  return (
    <Row
      read={read}
      mark={<StateMark tone={tone} />}
      title={
        <>
          <span className="font-medium">
            {standing ? 'Loads fail' : 'Loads failed'}
          </span>{' '}
          · {reason.title}
        </>
      }
      link={
        <NextPage
          item={item}
          env={env}
          says={standing ? undefined : 'See what happened'}
          onOpen={onOpen}
        />
      }
      {...row}
    >
      <p className="mt-1 mb-0 text-xs leading-relaxed">
        {standing ? reasonStory(reason, { nameOf }) : overWords(reason)}
      </p>
      <p className={small}>
        {standing ? 'Since ' : ''}
        {dayAndClock(since, zone)}.{' '}
        {reason.run_count > 1
          ? `${counted(reason.run_count, 'run')} failed for this in 7 days, the last one ${whenWords(reason.last_failed_at, zone, now)}.`
          : ''}
      </p>
    </Row>
  )
}

const over = new Set(['over', 'solved'])

function ProblemRow({
  item,
  env,
  now: _,
  onOpen,
  ...row
}: RowProps & { item: ProblemItem }) {
  const zone = useTimeZone()
  return (
    <Row
      read={item.read}
      mark={<StateMark tone={over.has(item.kind) ? 'ok' : 'warn'} />}
      title={
        <>
          <span className="font-medium">{problemNews(item)}</span> ·{' '}
          {item.title}
        </>
      }
      link={<NextPage item={item} env={env} onOpen={onOpen} />}
      {...row}
    >
      {item.asset_id ? (
        <p className="mt-1 mb-0 break-all font-mono text-xs text-text-3">
          {item.asset_id}
        </p>
      ) : null}
      <p className={small}>
        {item.domain ? `${item.domain}. ` : ''}
        {dayAndClock(item.occurred_at, zone)}.
      </p>
    </Row>
  )
}
