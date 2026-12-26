/** One job on a page of its own. */
import { Link, createFileRoute, redirect } from '@tanstack/react-router'
import { z } from 'zod'
import { getPipelineJob } from '@/lib/data/api/pipelines'
import { useRefresh } from '@/lib/use-refresh'
import { formatJobLabel } from '@/lib/utils'
import { JobView } from '@/components/pipelines/job'
import { PageHeader } from '@/components/phlo/page'
import { Missing, PageSkeleton } from '@/components/phlo/states'
import { Pane } from '@/components/ui/split'

export const Route = createFileRoute('/_app/pipelines/$jobName')({
  validateSearch: z.object({ run: z.string().min(1).optional() }),
  loaderDeps: ({ search }) => ({ env: search.env, run: search.run }),
  loader: ({ params, deps }) => {
    if (deps.run)
      throw redirect({
        to: '/runs/$runId',
        params: { runId: deps.run },
        search: { env: deps.env },
        replace: true,
      })
    return getPipelineJob({ data: { id: params.jobName, env: deps.env } })
  },
  head: ({ params }) => ({ meta: [{ title: `${params.jobName} · phlo` }] }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such job"
      action={<Link to="/pipelines">See all jobs</Link>}
    >
      It was removed from the project, or it has another name now.
    </Missing>
  ),
  component: PipelinePage,
})

function PipelinePage() {
  const page = Route.useLoaderData()
  useRefresh(30)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Jobs and schedules', to: '/pipelines' }]}
        title={formatJobLabel(page.job.id)}
      />
      <Pane>
        <JobView page={page} alone />
      </Pane>
    </>
  )
}
