/** The tables that are loaded straight from a source, and what loads each of them. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { sourceJobIds } from '@/lib/data/api/sources'
import { moment } from '@/lib/time'
import { JobName } from '@/components/pipelines/job-name'
import { tableName } from '@/lib/words'
import { LateAfter } from '@/components/assets/late-after'
import { WhatItIs } from '@/components/assets/said'
import { TableDomain } from '@/components/assets/table-domain'
import { TableOwner } from '@/components/assets/table-owner'
import { StateMark } from '@/components/ui/marks'
import { buttonVariants } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import { Block, Line, Lines, PickHeader } from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { MarkTone } from '@/components/ui/marks'
import type { Column, Group } from '@/components/ui/table'
import type { Source, getSources } from '@/lib/data/api/sources'

type Jobs = Awaited<ReturnType<typeof getSources>>['jobs']

const freshness: Record<
  NonNullable<Source['freshness_status']>,
  { tone: MarkTone; says: string }
> = {
  fresh: { tone: 'ok', says: 'Up to date' },
  stale: { tone: 'warn', says: 'Behind' },
  unknown: { tone: 'none', says: 'Not known' },
}
const freshnessOf = (source: Source) =>
  freshness[source.freshness_status ?? 'unknown']

// A table can only be behind once someone has said how old it may be.
const onTime = (source: Source) =>
  source.freshness_reason === 'missing_sla'
    ? 'No limit set'
    : freshnessOf(source).says

const cameFrom = (source: Source) =>
  source.source_name ?? source.compute_kind ?? 'Not said'

const loadedAt = (source: Source, zone: string, now: string) =>
  source.loaded_at ? moment(source.loaded_at, zone, now) : 'Never'
const lastRun = (source: Source) =>
  source.last_run_id ?? source.materializations?.[0]?.run_id

const columns = (
  zone: string,
  now: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<Source>> => [
  {
    key: 'table',
    head: 'Table',
    title: ({ id }) => id,
    className: '@max-two/page:flex-1',
    cell: (source) => (
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={freshnessOf(source).tone} />
        <RowButton
          onClick={() => onPick(source.id)}
          aria-current={source.id === picked ? 'true' : undefined}
          className="font-mono text-[12.5px]"
        >
          {tableName(source.id)}
        </RowButton>
      </span>
    ),
  },
  {
    key: 'from',
    head: 'Comes from',
    width: '26%',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: cameFrom,
    cell: cameFrom,
  },
  {
    key: 'state',
    head: 'Up to date?',
    width: '104px',
    className: 'text-muted-foreground',
    cell: onTime,
  },
  {
    key: 'loaded',
    head: 'Last loaded',
    width: '116px',
    className: 'text-muted-foreground',
    cell: (source) => loadedAt(source, zone, now),
  },
]

export function SourceRows({
  groups,
  zone,
  now,
  picked,
  onPick,
  empty,
}: {
  /** Under a heading for each domain. */
  groups: Array<Group<Source>>
  zone: string
  now: string
  picked: string | undefined
  onPick: (id: string) => void
  empty: React.ReactNode
}) {
  return (
    <DataTable
      label="Sources"
      frameless
      stacks
      groups={groups}
      rowKey={({ id }) => id}
      isSelected={({ id }) => id === picked}
      columns={columns(zone, now, picked, onPick)}
      empty={empty}
    />
  )
}

export function SourcePane({
  env,
  source,
  jobs,
  zone,
  now,
  ...steps
}: Steps & {
  env: string
  source: Source
  jobs: Jobs
  zone: string
  now: string
}) {
  const quiet = buttonVariants({ variant: 'outline' })
  const run = lastRun(source)
  const loadedBy =
    jobs.state === 'available' ? sourceJobIds(source, jobs.data.items) : []
  return (
    <>
      <PickHeader
        mark={<StateMark tone={freshnessOf(source).tone} />}
        title={<span title={source.id}>{tableName(source.id)}</span>}
        code
        {...steps}
        actions={
          <>
            {run ? (
              <Link
                to="/runs/$runId"
                params={{ runId: run }}
                search={{ env }}
                className={quiet}
              >
                Its last run
              </Link>
            ) : null}
            <Link
              to="/assets/$assetId"
              params={{ assetId: source.id }}
              search={{ env }}
              className={quiet}
            >
              Open the table
            </Link>
          </>
        }
      >
        <WhatItIs env={env} table={source.id} text={source.description} />
      </PickHeader>
      <FactStrip
        items={[
          ['Comes from', cameFrom(source)],
          ['Last loaded', loadedAt(source, zone, now)],
          [
            'Is it up to date?',
            <React.Fragment key="fresh">
              {onTime(source)}{' '}
              <LateAfter
                env={env}
                table={source.id}
                seconds={source.freshness_sla_seconds ?? null}
                from={source.freshness_from ?? null}
                missing={source.freshness_reason === 'missing_sla'}
              />
            </React.Fragment>,
          ],
          [
            'Domain',
            <TableDomain
              key="domain"
              env={env}
              table={source.id}
              domain={source.domain}
              said={source.domain_said}
            />,
          ],
          [
            'Owner',
            <TableOwner
              key="owner"
              env={env}
              table={source.id}
              owner={source.owner ?? null}
            />,
          ],
        ]}
      />
      <Block title="Jobs that load it" flush={loadedBy.length > 0}>
        {loadedBy.length ? (
          <Lines label="Jobs that load it" lined>
            {loadedBy.map((job) => (
              <Line key={job}>
                <Link
                  to="/pipelines/$jobName"
                  params={{ jobName: job }}
                  search={{ env }}
                  className="font-mono text-[12.5px]"
                >
                  <JobName id={job} />
                </Link>
              </Line>
            ))}
          </Lines>
        ) : (
          <Said>
            {jobs.state === 'unavailable'
              ? `The jobs could not be read. ${jobs.error}`
              : 'No job loads it. Someone has to load it by hand.'}
          </Said>
        )}
      </Block>
    </>
  )
}
