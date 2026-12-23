/** One reason that loads failed, on a page of its own. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getReason, rangeSchema } from '@/lib/data/api/activity'
import { useRefresh } from '@/lib/use-refresh'
import { CauseView } from '@/components/activity/cause'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Pane } from '@/components/ui/split'

export const Route = createFileRoute('/_app/runs/causes/$causeId')({
  validateSearch: z.object({ range: rangeSchema.catch('7d').default('7d') }),
  loaderDeps: ({ search }) => ({ env: search.env, range: search.range }),
  loader: async ({ params, deps }) => {
    try {
      return await getReason({ data: { ...deps, id: params.causeId } })
    } catch (error) {
      // Runs leave the chosen time as it moves on, and a fixed reason goes with them.
      if (error instanceof Error && error.message.includes('Nothing failed'))
        return null
      throw error
    }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.title ?? 'Failed runs'} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  component: CausePage,
})

function CausePage() {
  const reason = Route.useLoaderData()
  const { env, range } = Route.useSearch()
  useRefresh(15)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Runs', to: '/runs' }]}
        title={reason ? 'Why runs failed' : 'Not failing any more'}
      />
      {reason ? (
        <Pane>
          <CauseView key={reason.id} env={env} reason={reason} />
        </Pane>
      ) : (
        <EmptyState
          className="m-6"
          title="Nothing failed for this reason lately"
          action={
            <Link to="/runs" search={{ env, range }}>
              See all runs
            </Link>
          }
        />
      )}
    </>
  )
}
