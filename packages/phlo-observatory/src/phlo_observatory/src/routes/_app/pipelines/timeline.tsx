/** When each job ran, and which jobs failed at about the same time. */
import * as React from 'react'
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { z } from 'zod'
import { getPipelineList } from '@/lib/data/api/pipelines'
import { clock, dayAndClock, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, listed, number } from '@/lib/words'
import {
  JobFilters,
  ViewSwitch,
  pipelineSearchSchema,
} from '@/components/pipelines/bits'
import {
  correlatedFailures,
  countStates,
  jobRows,
  pipelineMatches,
} from '@/components/pipelines/evidence'
import {
  STEPS,
  TimelineGrid,
  looks,
  within,
} from '@/components/pipelines/timeline-grid'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Said } from '@/components/ui/notice'
import { Block, Line, Lines, Pane } from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import { quotedName, useJobName } from '@/components/pipelines/job-name'
import { cn } from '@/lib/utils'
import type { PipelineSearch } from '@/components/pipelines/bits'

export const Route = createFileRoute('/_app/pipelines/timeline')({
  validateSearch: pipelineSearchSchema.extend({
    range: z.enum(['24h', '7d']).default('24h'),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps }) => getPipelineList({ data: deps.env }),
  head: () => ({ meta: [{ title: 'Run timeline · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: TimelinePage,
})

const minutes = { '24h': 30, '7d': 210 }

function TimelinePage() {
  const { jobs, runs, env, observed_at, maintenance } = Route.useLoaderData()
  const nameOf = useJobName()
  const search = Route.useSearch()
  const { me } = getRouteApi('/_app').useLoaderData()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  useRefresh(30)
  const { range } = search
  const step = minutes[range] * 60_000
  const over = {
    step,
    start: (Math.floor(Date.parse(observed_at) / step) + 1 - STEPS) * step,
  }
  const all = React.useMemo(() => jobRows(jobs, runs), [jobs, runs])
  const rows = all.filter((row) => pipelineMatches(row, search, me))
  const ran = rows.filter((row) => within(row.runs, over).length)
  const together = correlatedFailures(
    jobs,
    ran.flatMap((row) => within(row.runs, over)),
  )
  const set = (next: PipelineSearch & { range?: '24h' | '7d' }) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace: true,
      resetScroll: false,
    })
  const quiet = rows.length - ran.length
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Jobs and schedules', to: '/pipelines' }]}
        title="Run timeline"
        views={<ViewSwitch current="timeline" env={env} />}
        actions={
          <Segmented
            aria-label="How far back to look"
            value={range}
            options={[
              { value: '24h', label: '24 hours' },
              { value: '7d', label: '7 days' },
            ]}
            onValueChange={(next) => set({ range: next })}
          />
        }
      />
      <Pane>
        <JobFilters
          jobs={jobs}
          counts={countStates(all)}
          search={search}
          onPick={set}
        />
        {ran.length ? (
          <>
            <TimelineGrid
              rows={ran}
              over={over}
              env={env}
              zone={zone}
              windows={maintenance.items}
            />
            <Legend />
          </>
        ) : null}
        <Said className="px-3 py-2">
          {ran.length ? '' : 'No job ran in this time. '}
          {ran.length && quiet
            ? `${number(quiet)} other ${quiet === 1 ? 'job' : 'jobs'} did not run in this time. `
            : ''}
          Each mark covers {range === '24h' ? 'half an hour' : '3½ hours'}. A
          failure is shown before other runs in the same mark.
        </Said>
        {together.length ? (
          <Block
            title="Jobs that failed at about the same time"
            aside="Same source, within 10 minutes"
            flush
          >
            <Lines label="Jobs that failed at about the same time" lined>
              {together.map(({ source, runs: failed }) => {
                const first = failed[0]
                const names = [...new Set(failed.map((run) => run.job_id))]
                return (
                  <Line
                    key={first.run_id}
                    aside={
                      <Link
                        to="/runs/$runId"
                        params={{ runId: first.run_id }}
                        search={{ env }}
                      >
                        The first, {clock(first.created_at, zone)}
                      </Link>
                    }
                  >
                    {counted(names.length, 'job')} that load from {source}{' '}
                    failed from {dayAndClock(first.created_at, zone)}:{' '}
                    {listed(
                      names.slice(0, 4).map((id) => quotedName(nameOf(id))),
                      names.length,
                    )}
                    . They may share a cause.
                  </Line>
                )
              })}
            </Lines>
          </Block>
        ) : null}
      </Pane>
    </>
  )
}

function Legend() {
  return (
    <div className="flex shrink-0 flex-wrap gap-x-4 gap-y-1 px-3 pt-2 text-xs text-muted-foreground">
      {(
        [
          ['worked', 'Worked'],
          ['failed', 'Failed'],
          ['cancelled', 'Stopped'],
          ['running', 'Running or waiting'],
        ] as const
      ).map(([state, label]) => (
        <span key={state} className="inline-flex items-center gap-1.5">
          <span className={cn('w-1.5 rounded-[1px]', looks[state])} />
          {label}
        </span>
      ))}
    </div>
  )
}
