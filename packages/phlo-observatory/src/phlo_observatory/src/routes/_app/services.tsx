/** The services this lakehouse runs on, with the ones that need someone first. */
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import {
  environmentServices,
  serviceHealthLabel,
  serviceHealthTone,
} from '@/lib/data/api/client'
import { moment, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, sentence } from '@/lib/words'
import { PageTitle, Panel } from '@/components/activity/panel'
import { servicesDown } from '@/components/phlo/nav-badges'
import { PageBody, PageHeader } from '@/components/phlo/page'
import {
  EmptyState,
  PageSkeleton,
  PanelUnavailable,
} from '@/components/phlo/states'
import { Dot } from '@/components/phlo/status'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/services')({
  head: () => ({ meta: [{ title: 'Services · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ServicesPage,
})

type Service = ObservatoryServiceList['items'][number]

const stateSays: Partial<Record<string, string>> = {
  healthy: 'Working',
  unhealthy: 'Not working',
  unavailable: 'Not answering',
  degraded: 'Working, with problems',
  inactive: 'Not running',
  unknown: 'Not known',
  'not configured': 'No health check',
  'not bound': 'Not part of this environment',
  'stale observation': 'Not checked lately',
}

function ServicesPage() {
  const { services } = getRouteApi('/_app').useLoaderData()
  const { env } = Route.useSearch()
  const zone = useTimeZone()
  useRefresh(30)
  if (!services)
    return (
      <>
        <PageHeader title="Services" />
        <PageBody className="lg:px-8 lg:py-7">
          <PanelUnavailable
            title="Services"
            message="phlo could not ask how the services are doing."
          />
        </PageBody>
      </>
    )
  const listed = environmentServices(services)
  const down = servicesDown(services)
  const working = listed.filter(
    (service) => serviceHealthTone(service) === 'ok',
  ).length
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Lakehouse', to: '/services' }]}
        title="Services"
      />
      <PageBody className="lg:px-8 lg:py-7">
        <PageTitle
          title={
            down.length
              ? `${counted(down.length, 'service')} ${down.length === 1 ? 'needs' : 'need'} someone`
              : listed.length
                ? 'Every service is up'
                : 'No services are watched'
          }
        >
          {listed.length ? `${working} of ${listed.length} are working.` : ''}
        </PageTitle>
        {listed.length ? (
          <Panel aria-label="Services">
            <ul className="m-0 list-none p-0">
              {listed.map((service) => (
                <ServiceRow
                  key={service.id}
                  service={service}
                  env={env}
                  zone={zone}
                />
              ))}
            </ul>
          </Panel>
        ) : (
          <EmptyState title="Nothing to show yet">
            Services show up here once the lakehouse is started with phlo
            services start.
          </EmptyState>
        )}
      </PageBody>
    </>
  )
}

function ServiceRow({
  service,
  env,
  zone,
}: {
  service: Service
  env: Env
  zone: string
}) {
  const label = serviceHealthLabel(service)
  const seen = service.observed_at
  return (
    <li className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 border-t border-line-soft px-4 py-3 text-[13px] first:border-t-0 md:grid-cols-[minmax(120px,200px)_190px_minmax(0,1fr)_auto] lg:px-5">
      <span className="truncate text-[13px] font-medium" title={service.id}>
        {service.id}
      </span>
      <span className="flex items-center gap-2 justify-self-end md:justify-self-start">
        <Dot tone={serviceHealthTone(service)} />
        {stateSays[label] ?? sentence(label)}
      </span>
      <span className="col-span-2 min-w-0 break-words text-muted-foreground md:col-span-1">
        {[
          service.detail ? sentence(service.detail) : '',
          service.response_time_seconds === null
            ? ''
            : `Answered in ${Math.max(1, Math.round(service.response_time_seconds * 1000))} ms`,
          seen && !service.detail
            ? `checked at ${moment(seen, zone, new Date().toISOString())}`
            : '',
        ]
          .filter(Boolean)
          .map((part, index) => (index ? part : sentence(part)))
          .join(', ')}
      </span>
      <Link
        to="/logs"
        search={{ env, service: service.id, show: 'everything', range: '6h' }}
        aria-label={`Logs of ${service.id}`}
      >
        Logs
      </Link>
    </li>
  )
}
