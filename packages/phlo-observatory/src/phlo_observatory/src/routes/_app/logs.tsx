/** Everything runs and services wrote. What is unusual comes first, and repeats are counted. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getActivityLogs } from '@/lib/data/api/activity'
import { clock, clockSeconds, day, moment, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import { counted, listed, number, tableName, teamName } from '@/lib/words'
import { PageTitle } from '@/components/activity/panel'
import { LogLines, plainLines } from '@/components/activity/run-lines'
import { SearchBox } from '@/components/activity/search-box'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { Segmented } from '@/components/ui/toggle-group'
import type * as React from 'react'
import type { ActivityLogs } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

const rangeSchema = z.enum(['6h', '24h', '3d'])
const hoursIn = { '6h': 6, '24h': 24, '3d': 72 }
const words = {
  '6h': 'in the last 6 hours',
  '24h': 'in the last 24 hours',
  '3d': 'in the last 3 days',
}
const firstEntries = 200
const mostEntries = 1000

const searchSchema = z.object({
  range: rangeSchema.catch('6h').default('6h'),
  q: z.string().optional(),
  team: z.string().optional(),
  service: z.string().optional(),
  show: z.enum(['unusual', 'everything']).catch('unusual').default('unusual'),
  more: z.boolean().optional().catch(undefined),
})

export const Route = createFileRoute('/_app/logs')({
  validateSearch: searchSchema,
  loaderDeps: ({ search: { env, range, q, team, service, more } }) => ({
    env,
    range,
    q,
    team,
    service,
    more,
  }),
  loader: ({ deps: { range, more, ...filter } }) =>
    getActivityLogs({
      data: {
        ...filter,
        hours: hoursIn[range],
        limit: more ? mostEntries : firstEntries,
      },
    }),
  head: () => ({ meta: [{ title: 'Logs · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: LogsPage,
})

function LogsPage() {
  const logs = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  useRefresh(30)
  const { env, range } = search
  const unusual = logs.unusual.length
  // A search looks through everything: what someone types is often an ordinary line.
  const everything = search.show === 'everything' || Boolean(search.q)
  const set = (next: Partial<z.infer<typeof searchSchema>>) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace: true,
      resetScroll: false,
    })
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title="Logs"
        actions={
          <Segmented
            aria-label="How far back to look"
            value={range}
            onValueChange={(next) => set({ range: next, more: undefined })}
            options={[
              { value: '6h', label: '6 hours' },
              { value: '24h', label: '24 hours' },
              { value: '3d', label: '3 days' },
            ]}
          />
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="flex flex-col gap-4 px-3 py-3 lg:p-4">
          <PageTitle
            title={
              unusual
                ? `${counted(unusual, 'unusual thing')} ${words[range]}`
                : `Nothing unusual ${words[range]}`
            }
          >
            {counted(logs.lines, 'line')} from runs and services. Lines that say
            the same thing are counted, not repeated.
          </PageTitle>
          <Histogram logs={logs} zone={zone} />
          <div className="flex flex-wrap items-center gap-2">
            <SearchBox
              value={search.q ?? ''}
              placeholder={`Search ${counted(logs.lines, 'line')}, or a table’s name`}
              onChange={(q) => set({ q: q || undefined, more: undefined })}
              className="w-full sm:w-auto sm:min-w-[260px] sm:flex-1"
            />
            <Select
              aria-label="Team"
              className="w-[150px]"
              value={search.team ?? ''}
              onValueChange={(team) =>
                set({ team: team || undefined, service: undefined })
              }
              options={[
                { value: '', label: 'All teams' },
                ...logs.teams.map((team) => ({
                  value: team,
                  label: teamName(team),
                })),
              ]}
            />
            <Select
              aria-label="Service"
              className="w-[170px]"
              value={search.service ?? ''}
              onValueChange={(service) =>
                set({ service: service || undefined, team: undefined })
              }
              options={[
                { value: '', label: 'All services' },
                ...logs.services.map((service) => ({
                  value: service,
                  label: service,
                })),
              ]}
            />
            <Segmented
              aria-label="Which lines to show"
              value={everything ? 'everything' : 'unusual'}
              onValueChange={(show) =>
                set({ show, q: show === 'unusual' ? undefined : search.q })
              }
              options={[
                { value: 'unusual', label: 'Unusual' },
                { value: 'everything', label: 'Everything' },
              ]}
            />
          </div>
        </div>
        {everything ? (
          <Everything
            env={env}
            logs={logs}
            zone={zone}
            service={search.service}
          />
        ) : (
          <Unusual env={env} logs={logs} zone={zone} />
        )}
        {everything && logs.entry_count > logs.entries.length ? (
          search.more ? (
            <Note>
              These are the newest {number(logs.entries.length)} of{' '}
              {number(logs.entry_count)} different lines. Search to find the
              others.
            </Note>
          ) : (
            <Button
              variant="more"
              onClick={() => set({ more: true })}
              className="lg:px-7"
            >
              Show more of the {number(logs.entry_count)} different lines
            </Button>
          )
        ) : null}
        <Note>
          {everything
            ? 'phlo keeps one example of each kind of line a service writes. The whole log of a run is on its page.'
            : 'phlo learns what each run and service usually writes, and hides the ordinary lines. Choose Everything to see them.'}
          {logs.learning.length
            ? ` It has watched ${listed(logs.learning)} for less than an hour, so it does not know ${logs.learning.length === 1 ? 'its' : 'their'} ordinary lines yet.`
            : ''}
        </Note>
      </div>
    </>
  )
}

function Everything({
  env,
  logs,
  zone,
  service = 'the service',
}: {
  env: Env
  logs: ActivityLogs
  zone: string
  service?: string
}) {
  // Nothing learns the lines of a service that runs as a process, so its file is shown.
  return logs.file_lines.length ? (
    <div className="border-t border-line-soft py-2">
      <LogLines
        label={`Newest lines of ${service}`}
        lines={plainLines(logs.file_lines)}
        zone={zone}
        wraps
      />
    </div>
  ) : (
    <Entries env={env} logs={logs} zone={zone} />
  )
}

const Note = ({ children }: { children: React.ReactNode }) => (
  <p className="m-0 border-t border-line-soft px-4 py-4 text-[12.5px] text-muted-foreground lg:px-4">
    {children}
  </p>
)

function Histogram({ logs, zone }: { logs: ActivityLogs; zone: string }) {
  const most = Math.max(1, ...logs.buckets.map((bucket) => bucket.lines))
  const start = Date.parse(logs.since)
  const at = (index: number) => start + index * logs.bucket_seconds * 1000
  const label = (time: number) =>
    logs.bucket_seconds * logs.buckets.length > 86_400
      ? `${day(time, zone)}, ${clock(time, zone)}`
      : clock(time, zone)
  if (!logs.buckets.length) return null
  const errors = logs.buckets.reduce((sum, bucket) => sum + bucket.errors, 0)
  return (
    <figure
      className="m-0 flex flex-col gap-1.5"
      aria-label={`Lines over time, with ${counted(errors, 'error')}`}
    >
      <div className="flex h-11 items-end gap-[2px] border-b border-border sm:gap-[3px]">
        {logs.buckets.map((bucket, index) => (
          <div
            key={index}
            title={`${label(at(index))}: ${counted(bucket.lines, 'line')}${bucket.errors ? `, ${counted(bucket.errors, 'error')}` : ''}${bucket.warnings ? `, ${counted(bucket.warnings, 'warning')}` : ''}`}
            className="flex h-full flex-1 items-end"
          >
            <span
              className={cn(
                'block w-full rounded-t-[2px]',
                bucket.errors
                  ? 'bg-bad'
                  : bucket.warnings
                    ? 'bg-warn'
                    : 'bg-border-strong',
              )}
              style={{
                height: bucket.lines
                  ? `${Math.max(8, (100 * bucket.lines) / most)}%`
                  : 0,
              }}
            />
          </div>
        ))}
      </div>
      <figcaption className="flex justify-between font-mono text-[11px] text-muted-foreground">
        <span>{label(start)}</span>
        <span>{label(at(logs.buckets.length / 2))}</span>
        <span>{label(at(logs.buckets.length))}</span>
      </figcaption>
    </figure>
  )
}

const kindSays: Record<string, { label: string; tone: 'bad' | 'warn' }> = {
  failed: { label: 'Failed', tone: 'bad' },
  down: { label: 'Went down', tone: 'bad' },
  unhealthy: { label: 'Not healthy', tone: 'bad' },
  stopped: { label: 'Stopped', tone: 'bad' },
  restarted: { label: 'Restarted', tone: 'warn' },
  changed: { label: 'Changed', tone: 'warn' },
  silent: { label: 'Went quiet', tone: 'warn' },
  new: { label: 'New', tone: 'warn' },
}

const row =
  'grid grid-cols-[minmax(0,1fr)_auto] items-baseline gap-x-4 gap-y-1 border-t border-line-soft px-4 py-3 text-[13px] md:grid-cols-[96px_minmax(100px,180px)_minmax(0,1fr)_auto] lg:px-4'

/** Today's lines say when to the second. Older ones need their day more. */
const when = (at: string, zone: string, now: string) =>
  day(at, zone) === day(now, zone)
    ? clockSeconds(at, zone)
    : moment(at, zone, now)

function Unusual({
  env,
  logs,
  zone,
}: {
  env: Env
  logs: ActivityLogs
  zone: string
}) {
  if (!logs.unusual.length)
    return (
      <p className="m-0 border-t border-line-soft px-4 py-5 text-[13px] text-text-2 lg:px-4">
        Everything wrote what it usually does.
      </p>
    )
  return (
    <ul aria-label="Unusual" className="m-0 list-none p-0">
      {logs.unusual.map((item, index) => {
        const kind = kindSays[item.kind]
        return (
          <li
            key={`${item.at}:${item.kind}:${item.subject}:${index}`}
            className={cn(
              row,
              item.reason_id && item.count > 1 && 'bg-accent-wash',
            )}
          >
            <time
              dateTime={item.at}
              className="col-span-2 font-mono text-xs text-muted-foreground md:col-span-1"
            >
              {when(item.at, zone, logs.observed_at)}
            </time>
            <span className="min-w-0 font-medium break-words">
              {tableName(item.subject)}
            </span>
            <div className="col-span-2 min-w-0 md:col-span-1">
              <p className="m-0 font-mono text-[12.5px] break-words whitespace-pre-wrap">
                {item.text}
              </p>
              {item.teams.length > 1 ? (
                <p className="m-0 mt-1 text-[12.5px] text-muted-foreground">
                  {item.teams.map(teamName).join(', ')}
                </p>
              ) : null}
            </div>
            <span className="col-start-2 row-start-2 flex items-center justify-end gap-2.5 self-start md:col-start-auto md:row-start-auto">
              {item.reason_id ? (
                <Link
                  to="/runs/causes/$causeId"
                  params={{ causeId: item.reason_id }}
                  search={{ env }}
                  className={buttonVariants({ variant: 'outline', size: 'sm' })}
                >
                  {item.count > 1
                    ? `See the ${number(item.count)} tables`
                    : 'Open'}
                </Link>
              ) : item.run_id ? (
                <Link
                  to="/runs/$runId"
                  params={{ runId: item.run_id }}
                  search={{ env }}
                  className={buttonVariants({ variant: 'outline', size: 'sm' })}
                >
                  Open the run
                </Link>
              ) : null}
              <Badge variant={kind?.tone ?? 'warn'}>
                {kind?.label ?? item.kind}
              </Badge>
            </span>
          </li>
        )
      })}
    </ul>
  )
}

function Entries({
  env,
  logs,
  zone,
}: {
  env: Env
  logs: ActivityLogs
  zone: string
}) {
  if (!logs.entries.length)
    return (
      <p className="m-0 border-t border-line-soft px-4 py-5 text-[13px] text-text-2 lg:px-4">
        No line matches.
      </p>
    )
  return (
    <ul aria-label="Log lines" className="m-0 list-none p-0">
      {logs.entries.map((entry, index) => (
        <li
          key={`${entry.at}:${entry.source}:${index}`}
          className={cn(
            row,
            'py-2',
            entry.level === 'error' && 'bg-bad-wash text-bad-ink',
            entry.level === 'warning' && 'bg-warn-wash text-warn-ink',
          )}
        >
          <time
            dateTime={entry.at}
            className="col-span-2 font-mono text-xs text-muted-foreground md:col-span-1"
          >
            {when(entry.at, zone, logs.observed_at)}
          </time>
          <span className="min-w-0 truncate font-medium" title={entry.source}>
            {entry.source_count > 1
              ? counted(entry.source_count, 'table')
              : tableName(entry.source)}
          </span>
          <p className="col-span-2 m-0 font-mono text-[12.5px] break-words whitespace-pre-wrap md:col-span-1">
            {entry.text}
          </p>
          <span className="col-start-2 row-start-2 flex justify-end gap-2.5 text-[12.5px] text-muted-foreground md:col-start-auto md:row-start-auto">
            {entry.count > 1 ? (
              <span className="tabular-nums">{number(entry.count)} times</span>
            ) : null}
            {entry.run_id ? (
              <Link
                to="/runs/$runId"
                params={{ runId: entry.run_id }}
                search={{ env }}
              >
                {entry.count > 1 ? 'Latest run' : 'Run'}
              </Link>
            ) : null}
          </span>
        </li>
      ))}
    </ul>
  )
}
