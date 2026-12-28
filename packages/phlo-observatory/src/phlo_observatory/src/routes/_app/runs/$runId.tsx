/** One run on a page of its own, with all of its log. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { useJobName } from '@/components/pipelines/job-name'
import { getRunPage } from '@/lib/data/api/activity'
import { moment, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { StateBadge, runName } from '@/components/activity/run-list'
import { RunLog } from '@/components/activity/run-lines'
import { RunView, runTitle } from '@/components/activity/run'
import { PageHeader } from '@/components/phlo/page'
import { Missing, PageSkeleton } from '@/components/phlo/states'
import { Pane } from '@/components/ui/split'

export const Route = createFileRoute('/_app/runs/$runId')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params, deps }) =>
    getRunPage({ data: { env: deps.env, id: params.runId } }),
  head: ({ loaderData }) => ({
    meta: [
      { title: `${loaderData ? runName(loaderData.story.run) : 'Run'} · phlo` },
    ],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such run"
      action={<Link to="/runs">See all runs</Link>}
    >
      phlo keeps runs for 30 days, so it can be older than that.
    </Missing>
  ),
  component: RunPage,
})

function RunPage() {
  const page = Route.useLoaderData()
  const { env, story } = page
  const { run } = story
  const zone = useTimeZone()
  const [full, setFull] = React.useState(false)
  const over = !['running', 'waiting'].includes(run.state)
  useRefresh(over ? 60 : 3)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title={`${runTitle(story, useJobName())}, ${moment(run.started_at ?? run.created_at, zone, page.observed_at)}`}
        meta={<StateBadge state={run.state} />}
      />
      <Pane>
        {full ? null : <RunView key={run.run_id} page={page} alone />}
        <RunLog
          key={`${env}:${run.run_id}`}
          env={env}
          runId={run.run_id}
          jobId={run.job_id}
          zone={zone}
          many={run.table_count > 1}
          finished={over}
          recorded={story.recorded}
          full={full}
          onFull={setFull}
        />
      </Pane>
    </>
  )
}
