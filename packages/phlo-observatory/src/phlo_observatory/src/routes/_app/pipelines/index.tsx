/** Every job, how it went lately and what starts it. */
import * as React from 'react'
import { createFileRoute, getRouteApi } from '@tanstack/react-router'
import { z } from 'zod'
import { getPipelineList } from '@/lib/data/api/pipelines'
import { useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted } from '@/lib/words'
import {
  JobFilters,
  ViewSwitch,
  pipelineSearchSchema,
} from '@/components/pipelines/bits'
import {
  countStates,
  jobRows,
  pipelineMatches,
} from '@/components/pipelines/evidence'
import { JobPane } from '@/components/pipelines/job'
import { JobRows } from '@/components/pipelines/jobs'
import { TurnedOff } from '@/components/pipelines/turned-off'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Split, usePicked } from '@/components/ui/split'

const searchSchema = pipelineSearchSchema.extend({
  /** The job beside the list. */
  pick: z.string().optional().catch(undefined),
})
type Search = Partial<z.infer<typeof searchSchema>>

export const Route = createFileRoute('/_app/pipelines/')({
  validateSearch: searchSchema,
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps }) => getPipelineList({ data: deps.env }),
  head: () => ({ meta: [{ title: 'Jobs and schedules · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: PipelinesPage,
})

function PipelinesPage() {
  const { jobs, runs, env, observed_at: now } = Route.useLoaderData()
  const search = Route.useSearch()
  const { me } = getRouteApi('/_app').useLoaderData()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  useRefresh(30)
  const all = React.useMemo(() => jobRows(jobs, runs), [jobs, runs])
  const rows = all.filter((row) => pipelineMatches(row, search, me))
  const set = (next: Search, replace = true) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace,
      resetScroll: false,
    })
  const { pick } = search
  const open = (id: string) => set({ pick: id }, pick !== undefined)
  const picking = usePicked(rows, ({ job }) => job.id, pick, open)
  return (
    <>
      <PageHeader
        title="Jobs and schedules"
        meta={counted(jobs.length, 'job')}
        views={<ViewSwitch current="list" env={env} />}
      />
      <Split
        name="jobs"
        side="detail"
        picked={pick !== undefined && picking.row !== undefined}
        list={
          <>
            <JobFilters
              jobs={jobs}
              counts={countStates(all)}
              search={search}
              onPick={(next) => set({ pick: undefined, ...next })}
            />
            <JobRows
              rows={rows}
              zone={zone}
              now={now}
              picked={picking.id}
              onPick={open}
              empty={
                jobs.length
                  ? 'No job matches.'
                  : 'There are no jobs yet. phlo makes them from the tables in workflows/.'
              }
            />
            <TurnedOff env={env} seen={now} />
          </>
        }
        detail={
          picking.row ? (
            <JobPane
              key={`${env}:${picking.row.job.id}`}
              env={env}
              id={picking.row.job.id}
              previous={picking.previous}
              next={picking.next}
              onBack={() => set({ pick: undefined })}
            />
          ) : undefined
        }
      />
    </>
  )
}
