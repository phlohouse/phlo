/** One reason that loads failed: what it holds up, what to check, and starting all of it again. */
import { Link, getRouteApi } from '@tanstack/react-router'
import { getReason, getRunPage } from '@/lib/data/api/activity'
import { fixesFor } from '@/lib/fixes'
import { runBars, stepTicks } from '@/lib/marks'
import { isPast, isRetrying, isStanding, overWords } from '@/lib/reasons'
import { moment, useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { JobName, useJobName } from '@/components/pipelines/job-name'
import {
  are,
  counted,
  number,
  tableName,
  tablesAndFiles,
  teamName,
} from '@/lib/words'
import { CommandLine } from '@/components/activity/command-line'
import { FewLines } from '@/components/activity/few-lines'
import { HeldTables } from '@/components/activity/held-tables'
import { Owner } from '@/components/activity/owner'
import { filesIn, reasonStory } from '@/components/activity/reason'
import {
  RetryButtons,
  RetryProgress,
  useRetries,
} from '@/components/activity/retry'
import { FixRowLink } from '@/components/file-tables/fix-link'
import { FactStrip, Facts } from '@/components/ui/facts'
import { ColumnBars, StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import {
  BackToList,
  Block,
  BlockPair,
  Line,
  Lines,
  ListPad,
  PickHeader,
} from '@/components/ui/split'
import { Ready } from '@/components/ui/ready'
import type * as React from 'react'
import type { Fact } from '@/components/ui/facts'
import type { ActivityRange, ReasonDetail } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'
import type { NameOfJob } from '@/components/pipelines/job-name'

/** How to get to the ones around it, and back to the list. */
export type Steps = {
  previous?: () => void
  next?: () => void
  onBack?: () => void
}

/** Reads a reason, for the pane beside a list. */
export function CausePane({
  env,
  id,
  range,
  ...steps
}: Steps & { env: Env; id: string; range: ActivityRange }) {
  const read = useRead(['reason', env, range, id], () =>
    getReason({ data: { env, id, range } }),
  )
  return read.value ? (
    <CauseView env={env} reason={read.value} {...steps} />
  ) : (
    <ListPad>
      <BackToList onBack={steps.onBack} />
      <Ready read={read} lines={8}>
        {() => null}
      </Ready>
    </ListPad>
  )
}

const waits = (table: ReasonDetail['tables'][number]) => !isPast(table.state)

const every = (hours: number) =>
  hours === 1 ? 'by hour' : hours === 24 ? 'by day' : `every ${hours} hours`

function standing(reason: ReasonDetail) {
  if (!isStanding(reason)) return reason.replaced_count ? 'warn' : 'ok'
  return isRetrying(reason) ? 'now' : 'bad'
}

/** What each failed run is called: by its job, or by the table and day it was for. */
const runNames = (reason: ReasonDetail, nameOf: NameOfJob) =>
  new Map([
    ...reason.jobs.map((job) => [job.run_id, nameOf(job.job_id)] as const),
    ...reason.tables.map(
      (table) => [table.run_id, tableName(table.asset_id)] as const,
    ),
    ...reason.tables.flatMap((table) =>
      table.missing.map(
        ({ partition, run_id: run }) =>
          [run, `${tableName(table.asset_id)} for ${partition}`] as const,
      ),
    ),
  ])

/** The table that the latest failure is about. One that had no turn says nothing about why. */
const lastTable = (reason: ReasonDetail) =>
  reason.tables
    .filter((table) => table.run_id === reason.latest_run_id)
    .toSorted((a, b) => +(a.state === 'held') - +(b.state === 'held'))
    .at(0)?.asset_id

export function CauseView({
  env,
  reason,
  ...steps
}: Steps & { env: Env; reason: ReasonDetail }) {
  const zone = useTimeZone()
  const now = reason.observed_at
  const jobName = useJobName()
  const nameOf = runNames(reason, jobName)
  const retries = useRetries({
    env,
    reasonId: reason.id,
    runIds: reason.retry_run_ids,
    nameOf: (id) => nameOf.get(id) ?? id.slice(0, 8),
  })
  const waiting = reason.tables.filter(waits)
  const last = lastTable(reason)
  const latest = last ? tableName(last) : nameOf.get(reason.latest_run_id)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={standing(reason)} />}
        title={reason.title}
        {...steps}
        actions={<RetryButtons retries={retries} />}
      >
        {isStanding(reason)
          ? reasonStory(reason, { nameOf: jobName })
          : overWords(reason)}
      </PickHeader>
      <RetryProgress env={env} retries={retries} />
      <FactStrip items={topFacts(reason, zone, now)} />
      <BlockPair>
        <Block title={`Failures ${every(reason.bucket_seconds / 3600)}`}>
          <ColumnBars
            label={`Failures over time, ${counted(reason.run_count, 'run')} in all`}
            tone="bad"
            bars={failureBars(reason, zone)}
            ticks={stepTicks(
              reason.buckets.length,
              { since: reason.buckets_since, seconds: reason.bucket_seconds },
              zone,
            )}
          />
        </Block>
        <Block title="What to check">
          <WhatToCheck env={env} reason={reason} />
        </Block>
      </BlockPair>
      <FewLines
        env={env}
        runId={reason.latest_run_id}
        table={last}
        zone={zone}
        title={`The last failure${latest ? `, ${latest}` : ''} ${whenWords(reason.last_failed_at, zone, now)}`}
        otherwise={reason.detail}
      />
      {reason.tables.length ? (
        <Block
          title={
            waiting.length
              ? 'What it holds up'
              : reason.replaced_count
                ? 'What it held up'
                : 'What has worked since'
          }
          flush
          aside={`${number(waiting.length || reason.tables.length)}, most used first`}
        >
          <HeldTables
            env={env}
            tables={reason.tables}
            first={10}
            zone={zone}
            now={now}
          />
          {reason.downstream_count ? (
            <Said className="px-3 py-1.5">
              {counted(reason.downstream_count, 'more table')}{' '}
              {are(reason.downstream_count)} built from these, and{' '}
              {are(reason.downstream_count, 'shows', 'show')} numbers from
              before this happened.
            </Said>
          ) : null}
          {reason.downstream_files ? (
            <Said className="px-3 py-1.5">
              {counted(reason.downstream_files, 'exported file')}{' '}
              {are(reason.downstream_files)} made from these, and{' '}
              {are(reason.downstream_files, 'was', 'were')} last written before
              this happened.
            </Said>
          ) : null}
        </Block>
      ) : null}
      {reason.jobs.length ? <Jobs env={env} jobs={reason.jobs} /> : null}
      <BlockPair>
        <Block title="Around the time it began">
          <Around env={env} reason={reason} zone={zone} now={now} />
        </Block>
        {reason.tables.length ? (
          <Block title="Who’s on it">
            <OnIt env={env} reason={reason} />
          </Block>
        ) : null}
      </BlockPair>
      <Block title="From the terminal">
        <CommandLine
          command={`phlo why ${(waiting[0] ?? reason.tables[0])?.asset_id ?? reason.latest_run_id}`}
        />
      </Block>
    </>
  )
}

function topFacts(
  reason: ReasonDetail,
  zone: string,
  now: string,
): Array<Fact> {
  const { stopped_count: stopped, recovered_count: loaded, teams } = reason
  const files = filesIn(reason)
  const [team, ...others] = teams
  return [
    !reason.tables.length
      ? reason.jobs.length
        ? ['Jobs', number(reason.jobs.length)]
        : ['No longer here', number(reason.gone_count)]
      : stopped
        ? files
          ? ['Behind', tablesAndFiles(stopped, files)]
          : ['Tables behind', number(stopped)]
        : reason.replaced_count
          ? ['Fail for another reason', number(reason.replaced_count)]
          : [
              'Worked since',
              tablesAndFiles(
                loaded,
                reason.tables.filter(({ kind }) => kind === 'file').length,
              ),
            ],
    ['Runs failed', number(reason.run_count)],
    [
      'Teams',
      !team
        ? 'None'
        : others.length
          ? number(teams.length)
          : teamName(team.team),
    ],
    [
      'Next try',
      reason.next_at
        ? `${moment(reason.next_at, zone, now)}, on schedule`
        : isRetrying(reason)
          ? 'Running now'
          : isStanding(reason)
            ? 'When you start it'
            : reason.replaced_count
              ? 'See the newer reason'
              : 'None needed',
    ],
  ]
}

const failureBars = (reason: ReasonDetail, zone: string) =>
  runBars(
    reason.buckets,
    { since: reason.buckets_since, seconds: reason.bucket_seconds },
    zone,
  ).map(({ bad = 0, says }) => ({ value: bad, says }))

function WhatToCheck({ env, reason }: { env: Env; reason: ReasonDetail }) {
  if (!isStanding(reason))
    return (
      <Said>
        {reason.replaced_count
          ? 'Nothing for this reason. Look at the reason it fails for now.'
          : reason.gone_count
            ? 'Nothing is left to fix.'
            : 'Nothing. It works again.'}
      </Said>
    )
  if (isRetrying(reason))
    return <Said>It is running again now. This keeps itself up to date.</Said>
  return (
    <ol className="m-0 flex list-decimal flex-col gap-1.5 pl-5 marker:text-muted-foreground">
      {fixesFor(reason).map((fix) => (
        <li key={fix.title} className="pl-1">
          <span className="font-medium">{fix.title}.</span> {fix.says}
          {fix.row ? (
            <div className="pt-1.5">
              <FixRowLink
                env={env}
                kind={reason.kind}
                asset={reason.tables.find(waits)?.asset_id}
              />
            </div>
          ) : null}
        </li>
      ))}
    </ol>
  )
}

const jobSays = {
  failed: 'Failed',
  held: 'Failed',
  retrying: 'Running again',
  replaced: 'Failed',
  recovered: 'Worked since',
}
const jobMark = {
  failed: 'bad',
  held: 'bad',
  retrying: 'now',
  replaced: 'bad',
  recovered: 'ok',
} as const

/** The jobs that build no table and failed, each with its latest failed run. */
function Jobs({ env, jobs }: { env: Env; jobs: ReasonDetail['jobs'] }) {
  return (
    <Block title={jobs.length === 1 ? 'The job' : 'Jobs'}>
      <Lines label="Jobs it stopped">
        {jobs.map((job) => (
          <Line
            key={job.job_id}
            mark={<StateMark tone={jobMark[job.state]} />}
            aside={jobSays[job.state]}
          >
            <Link
              to="/runs/$runId"
              params={{ runId: job.run_id }}
              search={{ env }}
            >
              <JobName id={job.job_id} />
            </Link>
          </Line>
        ))}
      </Lines>
    </Block>
  )
}

/** When it last worked and first failed, and what else was different then. */
function Around({
  env,
  reason,
  zone,
  now,
}: {
  env: Env
  reason: ReasonDetail
  zone: string
  now: string
}) {
  const latest = useRead(['run', env, reason.latest_run_id], () =>
    getRunPage({ data: { env, id: reason.latest_run_id } }),
  )
  const worked = reason.tables
    .flatMap((table) =>
      table.last_worked_at && table.last_worked_at < reason.first_failed_at
        ? table.last_worked_at
        : [],
    )
    .toSorted()
    .at(-1)
  const at = (when: string) => (
    <span className="tabular-nums">{moment(when, zone, now)}</span>
  )
  const items: Array<Fact> = []
  if (worked) items.push([at(worked), 'Last load that worked'])
  items.push([at(reason.first_failed_at), 'First failure'])
  if (reason.run_count > 1)
    items.push([
      at(reason.last_failed_at),
      `Latest of ${counted(reason.run_count, 'failure')}`,
    ])
  const guesses: Array<React.ReactNode> = latest.value?.story.probably ?? []
  return (
    <>
      <Facts keyWidth={96} items={items} />
      {guesses.length ? (
        <ul aria-label="What else was different" className="mt-1.5 mb-0 pl-5">
          {guesses.map((guess, index) => (
            <li key={index}>{guess}</li>
          ))}
        </ul>
      ) : null}
    </>
  )
}

function OnIt({ env, reason }: { env: Env; reason: ReasonDetail }) {
  const { incidents, me } = getRouteApi('/_app').useLoaderData()
  return (
    <div className="flex flex-col gap-2">
      <Owner
        env={env}
        reason={reason}
        incidents={incidents}
        me={me.email ?? me.subject}
      />
    </div>
  )
}
