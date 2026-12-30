/** Changes the text of a report. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { ReportEditor } from '@/components/reports/report-editor'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { getReport, saveReport } from '@/lib/data/api/reports'
import { startSettings } from '@/lib/reports'
import { requirePage } from '@/lib/capability-pages'
import type { Report } from '@/lib/data/api/reports'

export const Route = createFileRoute('/_app/reports/$name/edit')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params, deps, context }) => {
    requirePage('reports', context)
    return getReport({ data: { env: deps.env, name: params.name } })
  },
  // What someone is writing is not read again under their hands.
  staleTime: Infinity,
  gcTime: 0,
  head: ({ loaderData, params }) => ({
    meta: [
      { title: `Edit ${loaderData?.summary.title ?? params.name} · phlo` },
    ],
  }),
  pendingComponent: PageSkeleton,
  component: EditReport,
})

function EditReport() {
  // Saving checks that the file is still the one that is on the screen, so this one is kept.
  const opened = Route.useLoaderData()
  const [report] = React.useState<Report>(opened)
  const { env } = Route.useSearch()
  const navigate = Route.useNavigate()
  const router = useRouter()
  const { name, title } = report.summary
  const back = () =>
    navigate({ to: '/reports/$name', params: { name }, search: { env } })
  if (report.text === null)
    return (
      <>
        <PageHeader
          crumbs={[{ label: 'Reports', to: '/reports' }]}
          title={title}
        />
        <PageBody>
          <EmptyState title="You can open this report, but not change it">
            Its author can let you change it, under Share.
          </EmptyState>
        </PageBody>
      </>
    )
  return (
    <ReportEditor
      key={name}
      env={env}
      name={name}
      start={report.text}
      // Then it is built with the access of whoever saves it.
      asItIs={report.changed_elsewhere}
      onClose={() => void back()}
      onSave={async (_, text) => {
        const answer = await saveReport({
          data: {
            env,
            name,
            text,
            digest: report.digest,
            // Without settings that can be read, it is for nobody but its author.
            settings: report.settings ?? startSettings,
          },
        })
        if (answer.state === 'refused') return answer.message
        await back()
        await router.invalidate()
        return null
      }}
    />
  )
}
