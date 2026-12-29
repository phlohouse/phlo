/** One job: how it went lately, what starts it and what it loads. */
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { getPipelineJob } from '@/lib/data/api/pipelines'
import { useRead } from '@/lib/use-read'
import { moment, span, useTimeZone } from '@/lib/time'
import { counted, listed, number, tableName } from '@/lib/words'
import { TableOwner } from '@/components/assets/table-owner'
import { FewLines } from '@/components/activity/few-lines'
import { stateLabel, stateMark } from '@/components/activity/run-list'
import { Button } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { ColumnBars, StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  BackToList,
  Block,
  BlockPair,
  Line,
  Lines,
  ListPad,
  PickHeader,
} from '@/components/ui/split'
import { JobActions } from './job-actions'
import {
  allOff,
  newestFirst,
  runsWords,
  stateOf,
  tookBars,
  usually,
} from './jobs'
import { JobWords } from './job-words'
import { JobSchedules } from './schedules'
import type { Steps } from '@/components/activity/cause'
import type { Env } from '@/lib/data/types'

type JobPage = Awaited<ReturnType<typeof getPipelineJob>>

/** Reads a job, for the pane beside a list. */
export function JobPane({
  env,
  id,
  ...steps
}: Steps & { env: Env; id: string }) {
  const read = useRead(['job', env, id], () =>
    getPipelineJob({ data: { env, id } }),
  )
  return read.value ? (
    <JobView page={read.value} {...steps} />
  ) : (
    <ListPad>
      <BackToList onBack={steps.onBack} />
      <Ready read={read} lines={8}>
        {() => null}
      </Ready>
    </ListPad>
  )
}

const starts = ({ job, schedules }: JobPage) => {
  if (allOff(job)) return 'No, it’s turned off'
  if (!schedules.length) return 'No'
  const on = schedules.filter(({ status }) => status === 'RUNNING').length
  return on ? 'Yes' : 'Paused'
}

export function JobView({
  page,
  alone = false,
  ...steps
}: Steps & { page: JobPage; alone?: boolean }) {
  const { job, env, schedules } = page
  const zone = useTimeZone()
  const now = page.observed_at
  const navigate = useNavigate()
  const runs = newestFirst(page.runs)
  const [latest] = runs
  const takes = usually(runs)
  const bars = tookBars(runs, zone, now)
  const failed = latest && stateOf(latest) === 'failed'
  return (
    <>
      <PickHeader
        mark={<StateMark tone={latest ? stateMark[stateOf(latest)] : 'none'} />}
        title={
          <>
            <span title={job.id}>{job.name}</span>{' '}
            <JobWords env={env} job={job} />
          </>
        }
        {...steps}
        actions={<JobActions page={page} alone={alone} />}
      >
        {job.description}
      </PickHeader>
      <FactStrip
        items={[
          [
            'Last run',
            latest
              ? `${stateLabel[stateOf(latest)]}, ${moment(latest.created_at, zone, now)}`
              : 'Never',
          ],
          ['Usually takes', takes === null ? 'Not known' : span(takes)],
          ['Starts by itself', starts(page)],
          ['Domain', listed(job.domains) || 'None'],
          ['Owner', <JobOwner key="owner" page={page} />],
        ]}
      />
      <BlockPair>
        <Block title="How long its last runs took" aside={runsWords(runs)}>
          {bars.length ? (
            <ColumnBars
              label="Length of the last runs, newest on the right"
              className="h-10"
              tone="quiet"
              bars={bars}
              onPick={(index) =>
                void navigate({
                  to: '/runs/$runId',
                  params: { runId: bars[index].runId },
                  search: { env },
                })
              }
            />
          ) : (
            <Said>It has not run yet.</Said>
          )}
        </Block>
        <Block title="What starts it">
          {allOff(job) ? (
            <Said>Nothing, while all that it updates is turned off.</Said>
          ) : (
            <JobSchedules schedules={schedules} />
          )}
        </Block>
      </BlockPair>
      {failed ? (
        <FewLines
          key={latest.run_id}
          env={env}
          runId={latest.run_id}
          title={`Why it failed, ${moment(latest.created_at, zone, now)}`}
          otherwise="phlo kept no lines of this run."
          zone={zone}
        />
      ) : null}
      <Loads page={page} />
      <Runs page={page} runs={runs} zone={zone} />
    </>
  )
}

/** A job's owners are those of the tables it updates, so they are named there. */
function JobOwner({ page: { job, env } }: { page: JobPage }) {
  const [only, ...others] = job.selected_assets.map((path) => path.join('/'))
  if (job.owners.length) return <>{job.owners.join(', ')}</>
  return only && !others.length ? (
    <TableOwner env={env} table={only} owner={null} />
  ) : (
    <>Nobody yet. Name one on the tables it updates.</>
  )
}

const first = 12

function Loads({ page: { job, env } }: { page: JobPage }) {
  const [all, setAll] = React.useState(false)
  const names = job.selected_assets.map((path) => path.join('/'))
  if (!names.length) return null
  return (
    <Block title="What it updates" aside={number(names.length)}>
      <ul
        aria-label="What it updates"
        className="m-0 flex list-none flex-wrap gap-x-4 gap-y-1 p-0"
      >
        {names.slice(0, all ? undefined : first).map((name) => (
          <li key={name} className="min-w-0">
            <Link
              to="/assets/$assetId"
              params={{ assetId: name }}
              search={{ env }}
              title={name}
              className="block truncate font-mono text-[12.5px]"
            >
              {tableName(name)}
              {job.turned_off.includes(name) ? (
                <span className="font-sans text-text-3"> turned off</span>
              ) : null}
            </Link>
          </li>
        ))}
        {names.length > first && !all ? (
          <li>
            <Button variant="link" onClick={() => setAll(true)}>
              {number(names.length - first)} more
            </Button>
          </li>
        ) : null}
      </ul>
    </Block>
  )
}

const step = 25

function Runs({
  page: { env, observed_at: now },
  runs,
  zone,
}: {
  page: JobPage
  runs: ReturnType<typeof newestFirst>
  zone: string
}) {
  const [shown, setShown] = React.useState(step)
  if (!runs.length) return null
  return (
    <Block title="Its runs" aside={counted(runs.length, 'run')} flush>
      <Lines label="Its runs" lined>
        {runs.slice(0, shown).map((run) => (
          <Line
            key={run.run_id}
            mark={<StateMark tone={stateMark[stateOf(run)]} />}
            aside={
              run.duration_seconds === null ? null : span(run.duration_seconds)
            }
          >
            <Link
              to="/runs/$runId"
              params={{ runId: run.run_id }}
              search={{ env }}
            >
              {moment(run.created_at, zone, now)}
            </Link>{' '}
            <span className="text-text-3">{stateLabel[stateOf(run)]}</span>
          </Line>
        ))}
      </Lines>
      {shown < runs.length ? (
        <Button variant="more" onClick={() => setShown(shown + step)}>
          Show {number(Math.min(step, runs.length - shown))} more of{' '}
          {number(runs.length)}
        </Button>
      ) : null}
    </Block>
  )
}
