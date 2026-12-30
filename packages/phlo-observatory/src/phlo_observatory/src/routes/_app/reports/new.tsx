/** Writes a new report, empty or about the rows of a query. */
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { ReportEditor } from '@/components/reports/report-editor'
import { PageSkeleton } from '@/components/phlo/states'
import { getReports, saveReport, startReport } from '@/lib/data/api/reports'
import { startSettings } from '@/lib/reports'
import { requirePage } from '@/lib/capability-pages'

export const Route = createFileRoute('/_app/reports/new')({
  validateSearch: z.object({
    title: z.string().max(200).optional().catch(undefined),
    sql: z.string().max(100_000).optional().catch(undefined),
  }),
  loaderDeps: ({ search: { env, title, sql } }) => ({ env, title, sql }),
  loader: async ({ deps: { env, title, sql }, context }) => {
    requirePage('reports', context)
    const [text, reports] = await Promise.all([
      startReport({
        data: {
          env,
          title: title?.trim() || 'New report',
          sql: sql?.trim() || 'SELECT 1 AS answer',
        },
      }),
      getReports({ data: { env } }),
    ])
    return { text, taken: reports.items.map(({ name }) => name) }
  },
  // What someone is writing is not read again under their hands.
  staleTime: Infinity,
  head: () => ({ meta: [{ title: 'New report · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: NewReport,
})

function NewReport() {
  const { text, taken } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const navigate = Route.useNavigate()
  const router = useRouter()
  return (
    <ReportEditor
      env={env}
      name={null}
      start={text}
      taken={taken}
      onClose={() => router.history.back()}
      onSave={async (name, written) => {
        const answer = await saveReport({
          data: {
            env,
            name,
            text: written,
            digest: null,
            settings: startSettings,
          },
        })
        if (answer.state === 'refused') return answer.message
        await navigate({
          to: '/reports/$name',
          params: { name },
          search: { env },
          replace: true,
        })
        return null
      }}
    />
  )
}
