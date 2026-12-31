/** The quick look at something in the bar: its steps, and what it says or came to beside them. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  ExplainButton,
  Explained,
  useExplain,
} from '@/components/ask/explained'
import { Days, loadFacts } from '@/components/activity/backfill'
import { FewLines } from '@/components/activity/few-lines'
import { JobLog, JobSaid, JobServices } from '@/components/work/job-parts'
import { StepList } from '@/components/work/steps'
import { Facts } from '@/components/ui/facts'
import { Notice, Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import { Block, ListPad } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import { getBackfill, getRunPage } from '@/lib/data/api/activity'
import { getHostJob, isOver } from '@/lib/data/api/host'
import { runSteps } from '@/lib/run-steps'
import { useTimeZone } from '@/lib/time'
import { readAgain, useRead } from '@/lib/use-read'
import { cn } from '@/lib/utils'
import { counted, number, sentence, tableName } from '@/lib/words'
import type { Read } from '@/components/ui/ready'
import type { RunStory } from '@/lib/data/api/activity'
import type { HostJobWithLines } from '@/lib/data/api/host'
import type { WorkItem } from '@/lib/data/api/work'
import type { Env } from '@/lib/data/types'

const often = 1_000
const seldom = 2_000

/** Two parts beside each other that scroll by themselves. Under each other on a phone. */
function Beside({
  first,
  second,
}: {
  first: React.ReactNode
  second: React.ReactNode
}) {
  const part = '@container min-w-0 @two/page:min-h-0 @two/page:overflow-y-auto'
  return (
    <div className="grid min-h-0 min-w-0 flex-1 grid-cols-1 content-start overflow-y-auto @two/page:grid-cols-[minmax(280px,2fr)_minmax(0,3fr)] @two/page:content-stretch @two/page:overflow-hidden">
      <div className={part}>{first}</div>
      <div
        className={cn(
          part,
          '@max-two/page:border-t @two/page:border-l',
          'border-line',
        )}
      >
        {second}
      </div>
    </div>
  )
}

const Waiting = <T,>({ read }: { read: Read<T> }) => (
  <ListPad className="flex-1">
    <Ready read={read} lines={6}>
      {() => null}
    </Ready>
  </ListPad>
)

/** Reads one until it is over, also while these pages are away for a moment. */
export function useJob(env: Env, id: string, first?: HostJobWithLines | null) {
  const read = useRead(
    ['host-job', env, id],
    () => getHostJob({ data: { env, id } }),
    !first || !isOver(first),
    {
      every: (job) => (job && isOver(job) ? undefined : often),
      withPage: false,
    },
  )
  return { ...read, value: read.value ?? first ?? null }
}

function JobDetails({ env, id }: { env: Env; id: string }) {
  const read = useJob(env, id)
  const job = read.value
  if (!job) return <Waiting read={read} />
  const steps = job.going?.steps ?? []
  const said = (
    <>
      <JobSaid job={job} />
      {job.going && !isOver(job) ? (
        <JobServices going={job.going} away={read.failing} />
      ) : null}
      <JobLog job={job} />
    </>
  )
  return steps.length ? (
    <Beside first={<StepList steps={steps} />} second={said} />
  ) : (
    <div className="@container min-w-0 flex-1 overflow-y-auto">{said}</div>
  )
}

/** The tables of a run that worked, with a way to each. */
function Changed({ env, tables }: { env: Env } & Pick<RunStory, 'tables'>) {
  return (
    <Block title="What changed" flush>
      <DataTable
        label="What changed"
        frameless
        rows={tables}
        rowKey={({ asset_id: id }) => id}
        columns={[
          {
            key: 'table',
            head: 'Table',
            kind: 'code',
            heads: true,
            cell: ({ asset_id: id }) => (
              <Link
                to="/assets/$assetId"
                params={{ assetId: id }}
                search={{ env }}
                title={id}
              >
                {tableName(id)}
              </Link>
            ),
          },
          {
            key: 'rows',
            head: 'What happened',
            width: '150px',
            cell: ({ rows }) =>
              rows === null ? 'Built again' : counted(rows, 'row'),
          },
          {
            key: 'checks',
            head: 'Checks',
            width: '120px',
            cell: ({ checks_passed: passed, checks_failed: failed }) =>
              passed + failed
                ? `${number(passed)} of ${number(passed + failed)} passed`
                : 'None',
          },
        ]}
      />
    </Block>
  )
}

function WhyItFailed({ env, story }: { env: Env; story: RunStory }) {
  const { run, reason, tables } = story
  const explaining = useExplain(run.run_id)
  const failed = tables.find(({ state }) => state === 'failed')
  return (
    <>
      <Block
        title="Why it stopped"
        aside={
          failed?.in_project ? (
            <Link
              to="/assets/$assetId"
              params={{ assetId: failed.asset_id }}
              search={{ env }}
            >
              Open {tableName(failed.asset_id)}
            </Link>
          ) : null
        }
      >
        <p className="m-0 [overflow-wrap:anywhere] text-text-2">
          {reason ? sentence(reason.title) : 'phlo kept no reason.'}
        </p>
        <ExplainButton {...explaining} />
      </Block>
      <Explained run={run.run_id} explaining={explaining} />
    </>
  )
}

const goes = ({ state }: Pick<RunStory['run'], 'state'>) =>
  state === 'running' || state === 'waiting'

function RunDetails({ env, id }: { env: Env; id: string }) {
  const zone = useTimeZone()
  const read = useRead(
    ['run', env, id],
    () => getRunPage({ data: { env, id } }),
    true,
    {
      every: (page) => (page && !goes(page.story.run) ? undefined : seldom),
      withPage: false,
    },
  )
  if (!read.value) return <Waiting read={read} />
  const { story } = read.value
  const { run, tables, reason } = story
  const going = goes(run)
  const steps = runSteps(story)
  const failed = tables.find(({ state }) => state === 'failed')
  const log = (
    <FewLines
      env={env}
      runId={id}
      table={failed?.asset_id}
      title="Log"
      zone={zone}
      every={going ? seldom : undefined}
      otherwise={
        reason?.detail ??
        (going
          ? 'Nothing has been written yet.'
          : 'phlo kept no lines of this run.')
      }
    />
  )
  return (
    <Beside
      first={
        steps.length ? (
          <StepList steps={steps} />
        ) : (
          <ListPad>
            <Said>
              {going
                ? 'It has not begun with anything yet.'
                : 'It built no table.'}
            </Said>
          </ListPad>
        )
      }
      second={
        <>
          {run.state === 'failed' ? (
            <WhyItFailed env={env} story={story} />
          ) : null}
          {run.state === 'worked' && tables.length ? (
            <Changed env={env} tables={tables} />
          ) : (
            log
          )}
        </>
      }
    />
  )
}

function LoadDetails({ env, id }: { env: Env; id: string }) {
  const zone = useTimeZone()
  const read = useRead(
    ['backfill', env, id],
    () => getBackfill({ data: { env, id } }),
    true,
    {
      every: (load) => (load && !goes(load.run) ? undefined : seldom),
      withPage: false,
    },
  )
  if (!read.value) return <Waiting read={read} />
  const load = read.value
  const { run, reasons } = load
  return (
    <Beside
      first={
        <>
          <ListPad>
            <Facts items={loadFacts(load, zone)} />
          </ListPad>
          {reasons.length ? (
            <Notice tone="bad" strip>
              {reasons.map(({ title }) => sentence(title)).join('. ')}
            </Notice>
          ) : null}
        </>
      }
      second={
        <>
          <Days load={load} />
          {run.state === 'waiting' ? null : (
            <FewLines
              env={env}
              runId={run.run_id}
              title="Log"
              zone={zone}
              every={run.state === 'running' ? seldom : undefined}
              otherwise="Nothing has been written yet."
            />
          )}
        </>
      }
    />
  )
}

export function WorkDetails({ env, item }: { env: Env; item: WorkItem }) {
  const { what, id, over } = item
  // How it ended shows at once, and not at the next look.
  React.useEffect(() => {
    if (over) void readAgain(what === 'host_job' ? 'host-job' : what, env)
  }, [what, env, over])
  if (what === 'host_job') return <JobDetails env={env} id={id} />
  return what === 'backfill' ? (
    <LoadDetails env={env} id={id} />
  ) : (
    <RunDetails env={env} id={item.run?.run_id ?? id} />
  )
}
