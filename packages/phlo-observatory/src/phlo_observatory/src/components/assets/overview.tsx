/** The first thing on a table's page: is it up to date, is it right, and what is in it. */
import * as React from 'react'
import { Await, Link } from '@tanstack/react-router'
import { ArrowRightIcon, FileIcon, LayersIcon } from 'lucide-react'
import {
  checksOf,
  freshness,
  hiddenHere,
  inSql,
  keeper,
  outcomeWords,
  rightness,
  size,
} from '@/lib/table-facts'
import { updatedWords } from '@/lib/table-words'
import { useTimeZone } from '@/lib/time'
import { cn } from '@/lib/utils'
import { are, counted, number, tableName, teamName } from '@/lib/words'
import { ExactRowCount } from '@/components/assets/exact-count'
import { HiddenNotice, SampleRows } from '@/components/assets/rows'
import { Dot, LayerSwatch, Mono } from '@/components/phlo/status'
import { Skeleton } from '@/components/ui/separator'
import { Heading } from '@/components/ui/heading'
import { SidePanel } from '@/components/ui/side'
import { Button } from '@/components/ui/button'
import { Facts } from '@/components/ui/facts'
import type { Fact } from '@/lib/table-facts'
import type {
  ApiAssetDetail,
  AssetChecks,
  AssetPreview,
  TableAccess,
} from '@/lib/data/api/assets'
import type { MapTable, TableAbout, TableMap } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

/** Read behind the rest of the page; an answer, or why there is none. */
export type Later<T> = Promise<
  { value: T; error: null } | { value: null; error: string }
>

export const later = <T,>(request: Promise<T>): Later<T> =>
  request.then(
    (value) => ({ value, error: null }),
    (error: unknown) => ({
      value: null,
      error: error instanceof Error ? error.message : 'It could not be read.',
    }),
  )

export type OverviewExtras = {
  rows: Later<AssetPreview> | null
  checks: Later<AssetChecks>
  map: Later<TableMap>
  /** The name its files go by, for a table made from files. */
  files: Later<string | null>
  access: Later<TableAccess> | null
}

const noAccess = Promise.resolve({ value: null, error: '' })

function Lines({ count }: { count: number }) {
  return (
    <div
      role="status"
      aria-label="Loading"
      className="flex flex-col gap-3 py-2"
    >
      {Array.from({ length: count }).map((_, index) => (
        <Skeleton key={index} className="h-4 w-full" />
      ))}
    </div>
  )
}

export function Ready<T>({
  from,
  lines,
  children,
}: {
  from: Later<T>
  lines: number
  children: (answer: Awaited<Later<T>>) => React.ReactNode
}) {
  return (
    <React.Suspense fallback={<Lines count={lines} />}>
      <Await promise={from}>{children}</Await>
    </React.Suspense>
  )
}

function Answer({
  question,
  fact,
  children,
}: {
  question: string
  fact: Fact
  children?: React.ReactNode
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1 border-line px-[18px] py-3.5 not-first:border-t sm:not-first:border-t-0 sm:not-first:border-l">
      <Heading level={2} size="label">
        {question}
      </Heading>
      <div className="flex items-center gap-2 text-[13px] font-medium">
        <Dot tone={fact.tone} className="shrink-0" />
        <span className="min-w-0 [overflow-wrap:anywhere]">{fact.words}</span>
      </div>
      <p className="m-0 text-[12.5px] leading-snug text-muted-foreground">
        {fact.more}
      </p>
      {children}
    </div>
  )
}

export function OverviewTab({
  asset,
  about,
  extras,
  env,
  jobs,
  onAddCheck,
}: {
  asset: ApiAssetDetail
  about: TableAbout
  extras: OverviewExtras
  env: Env
  jobs: Array<string>
  onAddCheck: (() => void) | null
}) {
  const zone = useTimeZone()
  const now = about.observed_at
  const stop = about.stopped_by
  return (
    <div className="grid min-h-0 grid-cols-1 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-7 px-4 py-6 lg:px-8">
        <section
          aria-label="How it is doing"
          className="grid rounded-xl border border-border-card sm:grid-cols-3"
        >
          <Answer
            question="Is it up to date?"
            fact={freshness(about, asset.freshness_sla_seconds, zone, now)}
          >
            {stop ? (
              <Link
                to="/runs/causes/$causeId"
                params={{ causeId: stop.reason_id }}
                search={{ env }}
                className="text-[12.5px] [overflow-wrap:anywhere]"
              >
                {stop.title}
              </Link>
            ) : null}
          </Answer>
          <Ready from={extras.checks} lines={2}>
            {({ value }) => (
              <Answer
                question="Is it right?"
                fact={
                  value
                    ? rightness(checksOf(value), zone, now)
                    : {
                        tone: 'neutral',
                        words: 'Not known',
                        more: 'Its checks could not be read',
                      }
                }
              />
            )}
          </Ready>
          <Answer question="Who looks after it?" fact={keeper(about)} />
        </section>
        <Rows asset={asset} about={about} extras={extras} env={env} />
        <section
          className="flex flex-col gap-3"
          aria-label="Where it comes from"
        >
          <Heading level={2}>Where it comes from</Heading>
          <Ready from={extras.map} lines={2}>
            {({ value, error }) =>
              value ? (
                <Trail map={value} asset={asset} env={env} zone={zone} />
              ) : (
                <Trouble>{error}</Trouble>
              )
            }
          </Ready>
        </section>
      </div>
      <SidePanel>
        <Owner about={about} />
        <section className="flex flex-col gap-1.5">
          <div className="flex items-baseline justify-between gap-2">
            <Heading level={3} size="label">
              Checks
            </Heading>
            {onAddCheck ? (
              <Button variant="link" onClick={onAddCheck}>
                Add a check
              </Button>
            ) : null}
          </div>
          <Ready from={extras.checks} lines={3}>
            {({ value, error }) =>
              value ? (
                <CheckList checks={value} asset={asset} env={env} />
              ) : (
                <Trouble>{error}</Trouble>
              )
            }
          </Ready>
        </section>
        <Files env={env} files={extras.files} />
        <WhoCanSee asset={asset} extras={extras} env={env} />
        <section className="flex flex-col gap-2.5">
          <Heading level={3} size="label">
            Details
          </Heading>
          <Details
            asset={asset}
            loaded={about.table.state !== 'never_loaded'}
            env={env}
            jobs={jobs}
          />
        </section>
      </SidePanel>
    </div>
  )
}

function Trouble({ children }: { children: React.ReactNode }) {
  return <p className="m-0 text-[13px] text-text-3">{children}</p>
}

function Rows({
  asset,
  about,
  extras,
  env,
}: {
  asset: ApiAssetDetail
  about: TableAbout
  extras: OverviewExtras
  env: Env
}) {
  if (!extras.rows || about.table.state === 'never_loaded')
    return (
      <section className="flex flex-col gap-1.5">
        <Heading level={2}>What’s in it</Heading>
        <p className="m-0 text-[13px] text-text-3">
          {extras.rows
            ? 'Nothing yet. Its rows show up here once it has loaded.'
            : 'phlo doesn’t know which table in the lakehouse this is, so it can’t show its rows.'}
        </p>
      </section>
    )
  return (
    <Ready from={extras.rows} lines={8}>
      {({ value, error }) =>
        value ? (
          <React.Suspense fallback={<Lines count={8} />}>
            <Await promise={extras.access ?? noAccess}>
              {(access) => {
                const hidden = hiddenHere(access.value)
                return (
                  <div className="flex min-w-0 flex-col gap-4">
                    {hidden ? <HiddenNotice hidden={hidden} /> : null}
                    <SampleRows
                      env={env}
                      asset={asset}
                      first={value}
                      hidden={hidden}
                    />
                  </div>
                )
              }}
            </Await>
          </React.Suspense>
        ) : (
          <section className="flex flex-col gap-1.5">
            <Heading level={2}>What’s in it</Heading>
            <Trouble>Its rows could not be read. {error}</Trouble>
          </section>
        )
      }
    </Ready>
  )
}

/** The way data took to get here, one step at a time. */
function Trail({
  map,
  asset,
  env,
  zone,
}: {
  map: TableMap
  asset: ApiAssetDetail
  env: Env
  zone: string
}) {
  const steps = [...map.built_from].reverse()
  return (
    <>
      <ol className="m-0 flex list-none flex-wrap items-stretch gap-y-3 p-0">
        {steps.length ? null : (
          <Step>
            <Card
              icon={<FileIcon className="size-3.5 text-muted-foreground" />}
              name={asset.source_name ?? 'Outside'}
              words={
                asset.source_name
                  ? 'Its source'
                  : 'phlo doesn’t know its source'
              }
            />
          </Step>
        )}
        {steps.map((step, index) => {
          const [first] = step.tables
          const count =
            step.tables.length +
            step.groups.reduce((sum, group) => sum + group.count, 0)
          if (!first) return null
          return (
            <Step key={index}>
              {count === 1 ? (
                <TableCard
                  table={first}
                  env={env}
                  zone={zone}
                  now={map.observed_at}
                />
              ) : (
                <Link
                  to="/assets/$assetId"
                  params={{ assetId: asset.id }}
                  search={{ env, tab: 'lineage' }}
                  className="flex min-w-0 text-foreground"
                >
                  <Card
                    icon={
                      <LayersIcon className="size-3.5 text-muted-foreground" />
                    }
                    name={counted(count, 'table')}
                    plain
                    words={`${tableName(first.asset_id)} and ${number(count - 1)} more`}
                  />
                </Link>
              )}
            </Step>
          )
        })}
        <li className="flex min-w-0">
          <Card
            icon={
              asset.layer ? <LayerSwatch layer={asset.layer} size="lg" /> : null
            }
            name={tableName(asset.id)}
            words="This table"
            here
          />
        </li>
      </ol>
      <p className="m-0 text-[13px] text-text-3">
        {map.depends
          ? `${counted(map.depends, 'thing')} ${are(map.depends, 'is', 'are')} built from it. `
          : 'Nothing is built from it yet. '}
        <Link to="/map" search={{ env, table: asset.id }}>
          See it on the map
        </Link>
      </p>
    </>
  )
}

function Step({ children }: { children: React.ReactNode }) {
  return (
    <li className="flex min-w-0 items-center">
      {children}
      <ArrowRightIcon
        className="mx-3 size-4 shrink-0 text-muted-foreground"
        aria-hidden
      />
    </li>
  )
}

function TableCard({
  table,
  env,
  zone,
  now,
}: {
  table: MapTable
  env: Env
  zone: string
  now: string
}) {
  const card = (
    <Card
      icon={
        table.layer ? (
          <LayerSwatch layer={table.layer} size="lg" />
        ) : table.inside ? null : (
          <FileIcon className="size-3.5 text-muted-foreground" />
        )
      }
      name={tableName(table.asset_id)}
      words={
        table.state
          ? updatedWords({ ...table, state: table.state }, zone, now)
          : 'From outside'
      }
      wrong={table.state === 'stopped' || table.state === 'late'}
    />
  )
  return table.inside ? (
    <Link
      to="/assets/$assetId"
      params={{ assetId: table.asset_id }}
      search={{ env }}
      title={table.asset_id}
      className="flex min-w-0 text-foreground"
    >
      {card}
    </Link>
  ) : (
    card
  )
}

function Card({
  icon,
  name,
  words,
  plain = false,
  wrong = false,
  here = false,
}: {
  icon: React.ReactNode
  name: string
  words: string
  plain?: boolean
  wrong?: boolean
  here?: boolean
}) {
  return (
    <span
      className={cn(
        'flex w-[186px] min-w-0 flex-col justify-center gap-1 rounded-[10px] border px-3 py-2.5',
        here
          ? 'border-primary'
          : 'border-border-card hover:border-border-strong',
      )}
    >
      <span className="flex min-w-0 items-center gap-2">
        {icon}
        <span
          className={cn(
            'truncate',
            plain ? 'text-[13px]' : 'font-mono text-xs',
          )}
        >
          {name}
        </span>
      </span>
      <span
        className={cn(
          'truncate text-xs text-muted-foreground',
          wrong && 'text-bad-text',
        )}
      >
        {words}
      </span>
    </span>
  )
}

function Owner({ about: { table } }: { about: TableAbout }) {
  return (
    <section className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        Owner
      </Heading>
      {table.owned ? (
        <p className="m-0 text-[13px]">{teamName(table.team)}</p>
      ) : (
        <p className="m-0 text-[13px] leading-normal text-text-3">
          Nobody yet. Add <Mono className="text-xs">owner</Mono> where the table
          is defined, and it is listed under that team here.
        </p>
      )}
    </section>
  )
}

const listedChecks = 6

function CheckList({
  checks,
  asset,
  env,
}: {
  checks: AssetChecks
  asset: ApiAssetDetail
  env: Env
}) {
  const all = checksOf(checks)
  if (!all.length)
    return (
      <Trouble>
        None yet. A check is something that should always be true, such as
        “every row has an id”.
      </Trouble>
    )
  const wrong = all.filter((check) => check.outcome !== 'passed')
  const ordered = [...wrong, ...all.filter((check) => !wrong.includes(check))]
  return (
    <>
      <ul className="m-0 list-none p-0">
        {ordered.slice(0, listedChecks).map((check) => (
          <li
            key={check.name}
            className="flex items-start gap-2.5 border-b border-line-soft py-2 text-[13px] last:border-0"
          >
            <Dot
              tone={outcomeWords[check.outcome].tone}
              className="mt-[5px] shrink-0"
            />
            <span className="min-w-0 [overflow-wrap:anywhere]">
              {check.words}
              {check.outcome === 'passed' ? null : (
                <span className="block text-xs text-muted-foreground">
                  {outcomeWords[check.outcome].words}
                </span>
              )}
            </span>
          </li>
        ))}
      </ul>
      <Link
        to="/assets/$assetId"
        params={{ assetId: asset.id }}
        search={{ env, tab: 'checks' }}
        className="text-[13px]"
      >
        {all.length > listedChecks
          ? `See all ${number(all.length)}`
          : 'See how they went'}
      </Link>
    </>
  )
}

/** For a table made from files: what someone can do with them. */
function Files({ env, files }: { env: Env; files: OverviewExtras['files'] }) {
  return (
    <React.Suspense fallback={null}>
      <Await promise={files}>
        {({ value: table }) =>
          table ? (
            <section className="flex flex-col gap-1.5 text-[13px]">
              <Heading level={3} size="label">
                Its files
              </Heading>
              <Link
                to="/file-tables/$table/keep"
                params={{ table }}
                search={{ env }}
              >
                Add a file, or say when to look for new ones
              </Link>
              <Link
                to="/file-tables/$table/checks"
                params={{ table }}
                search={{ env }}
              >
                Change what must be true of each row
              </Link>
              <Link
                to="/file-tables/$table"
                params={{ table }}
                search={{ env }}
              >
                See what was read, or take the table back
              </Link>
            </section>
          ) : null
        }
      </Await>
    </React.Suspense>
  )
}

function WhoCanSee({
  asset,
  extras,
  env,
}: {
  asset: ApiAssetDetail
  extras: OverviewExtras
  env: Env
}) {
  if (!extras.access) return null
  return (
    <section className="flex flex-col gap-1.5">
      <Heading level={3} size="label">
        Who can see it
      </Heading>
      <Ready from={extras.access} lines={1}>
        {({ value, error }) => {
          if (!value) return <Trouble>{error}</Trouble>
          const hidden = value.policy?.column_masks.length ?? 0
          const open = !value.policy
          return (
            <>
              <div className="flex justify-between gap-3 text-[13px]">
                <span>Everyone in the project</span>
                <span className="text-right text-muted-foreground">
                  {open
                    ? 'All columns'
                    : hidden
                      ? `All but ${counted(hidden, 'column')}`
                      : 'Some rows'}
                </span>
              </div>
              <Link
                to="/assets/$assetId"
                params={{ assetId: asset.id }}
                search={{ env, tab: 'access' }}
                className="text-[13px]"
              >
                See what each person gets
              </Link>
            </>
          )
        }}
      </Ready>
    </section>
  )
}

function Details({
  asset,
  loaded,
  env,
  jobs,
}: {
  asset: ApiAssetDetail
  loaded: boolean
  env: Env
  jobs: Array<string>
}) {
  const named = jobs.filter((job) => !job.startsWith('__ASSET_JOB'))
  const { transform } = asset
  const items: Array<[React.ReactNode, React.ReactNode]> = []
  if (loaded)
    items.push([
      'Rows',
      <ExactRowCount key={`${env}:${asset.id}`} asset={asset} env={env} />,
    ])
  if (asset.size_bytes != null) items.push(['Size', size(asset.size_bytes)])
  if (asset.relation)
    items.push([
      'In queries',
      <Mono key="relation" className="min-w-0 text-xs break-all">
        {inSql(asset.relation)}
      </Mono>,
    ])
  if (asset.compute_kind)
    items.push(['Built with', asset.compute_kind.split(' · ')[0]])
  if (transform?.path)
    items.push([
      'Written in',
      <Link
        key="path"
        to="/models"
        search={{ env, model: asset.id }}
        className="font-mono text-xs break-all"
      >
        {transform.path}
      </Link>,
    ])
  if (named.length)
    items.push([
      'Loaded by',
      <span key="jobs" className="flex min-w-0 flex-col gap-1">
        {named.map((job) => (
          <Link
            key={job}
            to="/pipelines/$jobName"
            params={{ jobName: job }}
            search={{ env }}
            className="truncate font-mono text-xs"
          >
            {job}
          </Link>
        ))}
      </span>,
    ])
  if (asset.sort_order?.length)
    items.push(['Kept in order of', asset.sort_order.join(', ')])
  return <Facts keyWidth={92} className="text-[13px]" items={items} />
}
