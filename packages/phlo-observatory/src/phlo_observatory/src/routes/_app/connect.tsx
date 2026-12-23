/** Connect BI tools, SQL clients and engines to the lakehouse (phlo connect). */
import { createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { Said } from '@/components/ui/notice'
import { getConnectPlan } from '@/lib/data/api/connect'
import { ConnectView } from '@/components/connect/connect-view'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton, RouteError } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'

export const Route = createFileRoute('/_app/connect')({
  validateSearch: z.object({ tool: z.string().optional() }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps }) => getConnectPlan({ data: { env: deps.env } }),
  head: () => ({ meta: [{ title: 'Connect · phlo' }] }),
  pendingComponent: PageSkeleton,
  errorComponent: RouteError,
  component: ConnectPage,
})

function ConnectPage() {
  const plan = Route.useLoaderData()
  const { tool } = Route.useSearch()
  const navigate = Route.useNavigate()
  return (
    <>
      <PageHeader
        title="Connect"
        actions={
          plan.reader ? (
            <Badge variant="ok">Tools can only read</Badge>
          ) : (
            <Badge variant="neutral">
              {plan.query_auth
                ? 'Tools can change data'
                : 'Tools need no sign-in'}
            </Badge>
          )
        }
      />
      {plan.problems.length ? (
        <Said tone="bad" as="div" className="border-b border-line px-3 py-1.5">
          {plan.problems.join(' ')}
        </Said>
      ) : null}
      <ConnectView
        plan={plan}
        selected={tool}
        onSelect={(name) =>
          void navigate({ search: (previous) => ({ ...previous, tool: name }) })
        }
      />
    </>
  )
}
