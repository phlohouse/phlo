/** Defines the incident detail route and loads its timeline and follow-ups. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { shortIncidentId } from '@/lib/incident-id'
import { getIncidentDetail } from '@/lib/data/api/incidents'
import { PageHeader } from '@/components/phlo/page'
import { Missing } from '@/components/phlo/states'
import { IncidentDetail } from '@/components/incidents/detail'
import { IncidentActions } from '@/components/incidents/header-actions'

export const Route = createFileRoute('/_app/incidents/$incidentId')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params, deps }) =>
    getIncidentDetail({ data: { env: deps.env, id: params.incidentId } }),
  head: ({ loaderData }) => ({
    meta: [
      {
        title: loaderData
          ? `#${shortIncidentId(loaderData.incident.id)} ${loaderData.incident.title} · phlo`
          : 'Incident · phlo',
      },
    ],
  }),
  notFoundComponent: () => (
    <Missing
      title="There is no such incident"
      action={<Link to="/incidents">See all incidents</Link>}
    />
  ),
  component: IncidentPage,
})

function IncidentPage() {
  const data = Route.useLoaderData()
  const { env } = Route.useSearch()
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Incidents', to: '/incidents' }]}
        title={
          <span title={data.incident.id}>
            #{shortIncidentId(data.incident.id)} {data.incident.title}
          </span>
        }
        actions={<IncidentActions env={env} incident={data.incident} />}
      />
      <IncidentDetail env={env} {...data} />
    </>
  )
}
