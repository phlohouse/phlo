/** One notification: loads that fail for one reason, or something that happened to an incident. */
import { Link } from '@tanstack/react-router'
import { CheckIcon } from 'lucide-react'
import { isRetrying, isStanding, overWords } from '@/lib/reasons'
import { dayAndClock, useTimeZone, whenWords } from '@/lib/time'
import { counted } from '@/lib/words'
import { reasonStory } from '@/components/activity/reason'
import { eventName } from '@/components/incidents/events'
import { Button } from '@/components/ui/button'
import { StateMark } from '@/components/ui/marks'
import type * as React from 'react'
import type {
  FailedLoadItem,
  IncidentItem,
  NotificationItem,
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
  return item.type === 'failed_load' ? (
    <FailedLoadRow item={item} {...row} />
  ) : (
    <IncidentRow item={item} {...row} />
  )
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

function FailedLoadRow({
  item: { reason, occurred_at: since, read },
  env,
  now,
  onOpen,
  ...row
}: RowProps & { item: FailedLoadItem }) {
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
        <Link
          to="/runs/causes/$causeId"
          params={{ causeId: reason.id }}
          search={{ env, range: '7d' }}
          className="text-xs"
          onClick={onOpen}
        >
          {standing ? 'See what to check' : 'See what happened'}
        </Link>
      }
      {...row}
    >
      <p className="mt-1 mb-0 text-xs leading-relaxed">
        {standing ? reasonStory(reason) : overWords(reason)}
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

function IncidentRow({
  item,
  env,
  now: _,
  onOpen,
  ...row
}: RowProps & { item: IncidentItem }) {
  const zone = useTimeZone()
  return (
    <Row
      read={item.read}
      mark={<StateMark tone="none" />}
      title={
        <>
          <span className="font-medium">{eventName(item.kind)}</span> ·{' '}
          {item.title}
        </>
      }
      link={
        <Link
          to="/incidents/$incidentId"
          params={{ incidentId: item.incident_id }}
          search={{ env }}
          className="text-xs"
          onClick={onOpen}
        >
          Open incident
        </Link>
      }
      {...row}
    >
      <p className="mt-1 mb-0 break-all font-mono text-xs text-text-3">
        {item.asset_id}
      </p>
      <p className={small}>
        {dayAndClock(item.occurred_at, zone)}, {item.actor_name}
      </p>
    </Row>
  )
}
