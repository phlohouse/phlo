/** One job on a page of its own. */
import { Link, createFileRoute, redirect } from '@tanstack/react-router'
import { z } from 'zod'
import { getJob } from '@/lib/data/api/jobs'
import { useRefresh } from '@/lib/use-refresh'
import { JobView } from '@/components/jobs/job'
import { PageHeader } from '@/components/phlo/page'
import { Missing, PageSkeleton } from '@/components/phlo/states'
import { Pane } from '@/components/ui/split'

export const Route = createFileRoute('/_app/jobs/$jobName')({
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
    return getJob({ data: { id: params.jobName, env: deps.env } })
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.job.name ?? 'Job'} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such job"
      action={<Link to="/jobs">See all jobs</Link>}
    >
      It was removed from the project, or it has another name now.
    </Missing>
  ),
  component: JobPage,
})

function JobPage() {
  const page = Route.useLoaderData()
  useRefresh(30)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Jobs and schedules', to: '/jobs' }]}
        title={page.job.name}
      />
      <Pane>
        <JobView page={page} alone />
      </Pane>
    </>
  )
}
