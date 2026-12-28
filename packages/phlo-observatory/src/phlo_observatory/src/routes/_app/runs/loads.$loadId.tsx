/** One load of many days, on a page of its own. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { useJobName } from '@/components/pipelines/job-name'
import { getBackfill } from '@/lib/data/api/activity'
import { partsWords } from '@/lib/backfills'
import { useRefresh } from '@/lib/use-refresh'
import { BackfillView, isGoing } from '@/components/activity/backfill'
import { StateBadge, runName } from '@/components/activity/run-list'
import { PageHeader } from '@/components/phlo/page'
import { Missing, PageSkeleton } from '@/components/phlo/states'
import { Pane } from '@/components/ui/split'

export const Route = createFileRoute('/_app/runs/loads/$loadId')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params, deps }) =>
    getBackfill({ data: { env: deps.env, id: params.loadId } }),
  head: ({ loaderData }) => ({
    meta: [
      { title: `${loaderData ? runName(loaderData.run) : 'Load'} · phlo` },
    ],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such load"
      action={<Link to="/runs">See all runs</Link>}
    >
      phlo keeps runs for 30 days, so it can be older than that.
    </Missing>
  ),
  component: BackfillPage,
})

function BackfillPage() {
  const load = Route.useLoaderData()
  const { run, progress } = load
  const title = runName(run, useJobName())
  useRefresh(isGoing(run) ? 10 : 30)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title={`${title}, ${partsWords(progress)}`}
        meta={<StateBadge state={run.state} />}
      />
      <Pane>
        <BackfillView key={progress.id} load={load} alone />
      </Pane>
    </>
  )
}
