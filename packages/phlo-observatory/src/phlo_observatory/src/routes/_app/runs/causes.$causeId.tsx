/** One reason that loads failed: what it stopped, what to do, and starting all of it again. */
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { CheckIcon, ChevronRightIcon, XIcon } from 'lucide-react'
import { z } from 'zod'
import { getReason, rangeSchema } from '@/lib/data/api/activity'
import { fixesFor } from '@/lib/fixes'
import { moment, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import {
  isRetrying,
  isStanding,
  standingCount,
  standingJobs,
} from '@/lib/reasons'
import { cn, formatJobLabel } from '@/lib/utils'
import { are, counted, number, tableName, teamName } from '@/lib/words'
import { namedJobs, stillShown } from '@/components/activity/reason'
import { CommandLine } from '@/components/activity/command-line'
import { Owner } from '@/components/activity/owner'
import { PageTitle, Panel } from '@/components/activity/panel'
import { RetryAll } from '@/components/activity/retry'
import { TableLinks } from '@/components/activity/table-list'
import { FixRowLink } from '@/components/file-tables/fix-link'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import type * as React from 'react'
import type { ReasonDetail } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/runs/causes/$causeId')({
  validateSearch: z.object({ range: rangeSchema.catch('7d').default('7d') }),
  loaderDeps: ({ search }) => ({ env: search.env, range: search.range }),
  loader: async ({ params, deps }) => {
    try {
      return await getReason({ data: { ...deps, id: params.causeId } })
    } catch (error) {
      // Runs leave the chosen time as it moves on, and a fixed reason goes with them.
      if (error instanceof Error && error.message.includes('Nothing failed'))
        return null
      throw error
    }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.title ?? 'Failed runs'} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  component: CausePage,
})

type ReasonTable = ReasonDetail['tables'][number]
const loadedAgain = (table: ReasonTable) => table.state === 'recovered'

function heading(reason: ReasonDetail) {
  const { stopped_count: stopped, kind, subject } = reason
  const jobs = standingJobs(reason)
  if (!isStanding(reason))
    return reason.recovered_count
      ? `Fixed: all ${counted(reason.recovered_count, 'table')} loaded again`
      : 'Fixed: it has worked since'
  if (!stopped)
    return jobs.length === 1
      ? `${namedJobs(jobs)} failed`
      : `${counted(jobs.length, 'job')} failed for the same reason`
  const tables = counted(stopped, 'table')
  if (jobs.length)
    return `${tables} and ${counted(jobs.length, 'job')} stopped for the same reason`
  if (kind === 'unreachable')
    return `${tables} ${are(stopped)} waiting for ${subject ?? 'a connection'}`
  if (kind === 'table')
    return `${tables} ${are(stopped, 'needs', 'need')} the table ${subject}`
  if (kind === 'column')
    return `${tables} ${are(stopped, 'needs', 'need')} the column ${subject}`
  return `${tables} stopped for the same reason`
}

function Standing({ reason }: { reason: ReasonDetail }) {
  if (!isStanding(reason)) return <Badge variant="ok">Fixed</Badge>
  return isRetrying(reason) ? (
    <Badge variant="info">Running again</Badge>
  ) : (
    <Badge variant="bad">Failing</Badge>
  )
}

function CausePage() {
  const reason = Route.useLoaderData()
  const { env } = Route.useSearch()
  const { incidents, me } = getRouteApi('/_app').useLoaderData()
  const zone = useTimeZone()
  useRefresh(15)
  if (!reason) return <Gone env={env} />
  const now = reason.last_failed_at
  const stopped = reason.tables.filter((table) => !loadedAgain(table))
  const lastWorked = stopped
    .flatMap((table) => table.last_worked_at ?? [])
    .toSorted()
    .at(-1)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title={reason.title}
        actions={<Standing reason={reason} />}
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto xl:flex-row xl:overflow-hidden">
        <div className="flex min-w-0 flex-1 flex-col gap-5 p-4 lg:p-8 xl:overflow-y-auto">
          <PageTitle title={heading(reason)}>
            {reason.stopped_count
              ? `${stillShown(reason)}${lastWorked ? `, at the latest ${moment(lastWorked, zone, now)}` : ''}.`
              : `It last failed at ${moment(reason.last_failed_at, zone, now)}.`}
          </PageTitle>
          {isStanding(reason) ? <WhatToDo env={env} reason={reason} /> : null}
          {reason.tables.length ? <Tables env={env} reason={reason} /> : null}
          {reason.jobs.length ? <Jobs env={env} jobs={reason.jobs} /> : null}
          {reason.downstream_count ? (
            <section className="flex flex-col gap-1.5">
              <h3 className="m-0 text-sm font-medium">Built from those</h3>
              <p className="m-0 text-[13px] text-text-2">
                {counted(reason.downstream_count, 'more table')}{' '}
                {are(reason.downstream_count)} built from these.{' '}
                {are(
                  reason.downstream_count,
                  'It still works',
                  'They still work',
                )}
                , with numbers from before this happened.
              </p>
            </section>
          ) : null}
        </div>
        <aside
          aria-label="More about this"
          className="flex shrink-0 flex-col gap-7 border-t border-line p-4 text-[13px] lg:p-6 xl:w-[340px] xl:overflow-y-auto xl:border-t-0 xl:border-l"
        >
          <Aside title="What happened">
            <History
              reason={reason}
              lastWorked={lastWorked}
              zone={zone}
              now={now}
            />
          </Aside>
          <Aside title="What it said">
            <pre className="m-0 max-h-56 overflow-auto rounded-lg bg-sunken p-3 font-mono text-[12px] leading-relaxed break-words whitespace-pre-wrap">
              {reason.detail}
            </pre>
            <Link
              to="/runs/$runId"
              params={{ runId: reason.latest_run_id }}
              search={{ env }}
            >
              Open the latest run, with its logs
            </Link>
          </Aside>
          {reason.tables.length ? (
            <Aside title="Who’s on it">
              <Owner
                env={env}
                reason={reason}
                incidents={incidents}
                me={me.email ?? me.subject}
              />
            </Aside>
          ) : null}
          <Aside title="From the terminal">
            <CommandLine
              command={`phlo why ${stopped[0]?.asset_id ?? reason.tables[0]?.asset_id ?? reason.latest_run_id}`}
            />
          </Aside>
        </aside>
      </div>
    </>
  )
}

function Gone({ env }: { env: Env }) {
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title="Not failing any more"
      />
      <EmptyState
        className="m-6"
        title="Nothing failed for this reason lately"
        action={
          <Link to="/runs" search={{ env }}>
            See all runs
          </Link>
        }
      />
    </>
  )
}

function WhatToDo({ env, reason }: { env: Env; reason: ReasonDetail }) {
  if (!reason.retry_run_ids.length)
    return (
      <Panel role="status" className="p-4 text-[13px] lg:p-5">
        {standingCount(reason) === 1 ? 'It is' : 'All of them are'} running
        again now. This page keeps itself up to date.
      </Panel>
    )
  const fixes = fixesFor(reason)
  const nameOf = new Map([
    ...reason.jobs.map(
      (job) => [job.run_id, formatJobLabel(job.job_id)] as const,
    ),
    ...reason.tables.map(
      (table) => [table.run_id, tableName(table.asset_id)] as const,
    ),
  ])
  return (
    <Panel className="flex flex-col gap-4 p-4 lg:p-5">
      <div className={cn('grid gap-5', fixes.length > 1 && 'md:grid-cols-2')}>
        {fixes.map((fix) => (
          <div key={fix.title} className="flex flex-col gap-1">
            <h3 className="m-0 text-sm font-medium">{fix.title}</h3>
            <p className="m-0 max-w-[80ch] text-[13px] leading-normal text-text-2">
              {fix.says}
            </p>
            {fix.row ? (
              <div className="pt-2">
                <FixRowLink
                  env={env}
                  kind={reason.kind}
                  asset={
                    reason.tables.find((table) => !loadedAgain(table))?.asset_id
                  }
                />
              </div>
            ) : null}
          </div>
        ))}
      </div>
      <RetryAll
        key={reason.id}
        env={env}
        reasonId={reason.id}
        runIds={reason.retry_run_ids}
        nameOf={(id) => nameOf.get(id) ?? id.slice(0, 8)}
      />
    </Panel>
  )
}

function Aside({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="flex min-w-0 flex-col gap-2.5">
      <h3 className="m-0 text-sm font-medium">{title}</h3>
      {children}
    </section>
  )
}

function Step({
  tone,
  title,
  children,
}: {
  tone: 'ok' | 'bad' | 'now'
  title: string
  children: React.ReactNode
}) {
  return (
    <li className="flex gap-3">
      <span
        aria-hidden
        className={cn(
          'mt-px inline-flex size-[22px] shrink-0 items-center justify-center rounded-full',
          tone === 'ok' && 'bg-ok-soft text-ok-text',
          tone === 'bad' && 'bg-bad-soft text-bad-text',
          tone === 'now' && 'border-2 border-primary',
        )}
      >
        {tone === 'ok' ? (
          <CheckIcon className="size-3" />
        ) : tone === 'bad' ? (
          <XIcon className="size-3" />
        ) : (
          <span className="size-2 rounded-full bg-primary" />
        )}
      </span>
      <div className="min-w-0">
        <div>{title}</div>
        <div className="text-[12.5px] text-muted-foreground">{children}</div>
      </div>
    </li>
  )
}

function History({
  reason,
  lastWorked,
  zone,
  now,
}: {
  reason: ReasonDetail
  lastWorked?: string
  zone: string
  now: string
}) {
  const retrying = reason.tables.filter((table) => table.state === 'retrying')
  return (
    <ol className="m-0 flex list-none flex-col gap-3.5 p-0">
      {lastWorked ? (
        <Step tone="ok" title="Last load that worked">
          {moment(lastWorked, zone, now)}
        </Step>
      ) : null}
      <Step tone="bad" title="First failure">
        {moment(reason.first_failed_at, zone, now)}
      </Step>
      {reason.run_count > 1 ? (
        <Step tone="bad" title={`Failed ${number(reason.run_count)} times`}>
          The latest at {moment(reason.last_failed_at, zone, now)}
        </Step>
      ) : null}
      {reason.recovered_count ? (
        <Step
          tone="ok"
          title={`${counted(reason.recovered_count, 'table')} loaded since`}
        >
          {reason.stopped_count
            ? `${number(reason.stopped_count)} still to go`
            : 'Nothing is left to do'}
        </Step>
      ) : null}
      {retrying.length ? (
        <Step tone="now" title={`Loading ${number(retrying.length)} again`}>
          This page keeps itself up to date
        </Step>
      ) : null}
    </ol>
  )
}

const jobSays = {
  failed: 'Failed',
  held: 'Failed',
  retrying: 'Running again',
  recovered: 'Worked since',
}

/** The jobs that build no table and failed, each with its latest failed run. */
function Jobs({ env, jobs }: { env: Env; jobs: ReasonDetail['jobs'] }) {
  return (
    <Panel aria-labelledby="jobs-heading" className="px-4 lg:px-5">
      <h3 id="jobs-heading" className="m-0 py-4 text-sm font-medium">
        {jobs.length === 1 ? 'The job' : `The ${number(jobs.length)} jobs`}
      </h3>
      <ul className="m-0 list-none p-0">
        {jobs.map((job) => (
          <li
            key={job.job_id}
            className="flex h-12 items-center justify-between gap-3 border-t border-line text-[13px]"
          >
            <Link
              to="/runs/$runId"
              params={{ runId: job.run_id }}
              search={{ env }}
              className="truncate"
            >
              {formatJobLabel(job.job_id)}
            </Link>
            <span className="shrink-0 text-muted-foreground">
              {jobSays[job.state]}
            </span>
          </li>
        ))}
      </ul>
    </Panel>
  )
}

function Tables({ env, reason }: { env: Env; reason: ReasonDetail }) {
  const teams = new Map<string, Array<ReasonTable>>()
  for (const table of reason.tables)
    teams.set(table.team, [...(teams.get(table.team) ?? []), table])
  const waiting = (tables: Array<ReasonTable>) =>
    tables.filter((table) => !loadedAgain(table)).length
  const ordered = [...teams].toSorted(
    ([, a], [, b]) => waiting(b) - waiting(a) || b.length - a.length,
  )
  return (
    <Panel aria-labelledby="tables-heading" className="px-4 lg:px-5">
      <div className="flex flex-wrap items-center justify-between gap-2 py-4">
        <h3 id="tables-heading" className="m-0 text-sm font-medium">
          {reason.tables.length === 1
            ? 'The table'
            : `The ${number(reason.tables.length)} tables`}
        </h3>
        <span className="text-[13px] text-muted-foreground">
          {reason.recovered_count
            ? `${number(reason.recovered_count)} loaded since`
            : 'None have loaded since'}
        </span>
      </div>
      {ordered.map(([team, tables], index) => {
        const left = waiting(tables)
        const done = tables.length - left
        const names = tables
          .toSorted((a, b) => Number(loadedAgain(a)) - Number(loadedAgain(b)))
          .map((table) => table.asset_id)
        return (
          <details
            key={team}
            open={index === 0}
            className="group border-t border-line"
          >
            <summary className="grid h-12 cursor-pointer list-none grid-cols-[14px_minmax(0,120px)_minmax(0,1fr)_auto] items-center gap-3 text-[13px] [&::-webkit-details-marker]:hidden">
              <ChevronRightIcon
                aria-hidden
                className="size-3.5 text-muted-foreground transition-transform group-open:rotate-90"
              />
              <span className="truncate" title={team}>
                {teamName(team)}
              </span>
              <span
                aria-hidden
                className="flex h-1.5 max-w-[440px] overflow-hidden rounded-full bg-soft"
              >
                <span
                  className="bg-ok-bar"
                  style={{ width: `${(100 * done) / tables.length}%` }}
                />
              </span>
              <span className="text-muted-foreground">
                {left ? `${number(left)} waiting` : 'All loaded'}
              </span>
            </summary>
            <div className="pb-4 pl-[26px]">
              <TableLinks tables={names} env={env} first={24} />
            </div>
          </details>
        )
      })}
    </Panel>
  )
}
