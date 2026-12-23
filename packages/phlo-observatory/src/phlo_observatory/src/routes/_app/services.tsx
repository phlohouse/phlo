/** The services this lakehouse runs on, with the ones that need someone first. */
import * as React from 'react'
import {
  Link,
  createFileRoute,
  getRouteApi,
  useRouter,
} from '@tanstack/react-router'
import {
  environmentServices,
  serviceHealthLabel,
  serviceHealthTone,
} from '@/lib/data/api/client'
import { getHostJobs, getHostServices, isOver } from '@/lib/data/api/host'
import { lasting } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { counted, memory, sentence } from '@/lib/words'
import { PageTitle } from '@/components/activity/panel'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { servicesDown } from '@/components/phlo/nav-badges'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { PageSkeleton, PanelUnavailable } from '@/components/phlo/states'
import { Dot } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import { DataTable } from '@/components/ui/table'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { HostJob, HostServices } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'
import type { HostChange } from '@/components/host/change-dialog'
import type { Column } from '@/components/ui/table'

export const Route = createFileRoute('/_app/services')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [seen, host] = await Promise.all([
      getHostServices({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { seen, host, now: new Date().toISOString() }
  },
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
  const { seen, host, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const [restarting, setRestarting] = React.useState<Service | null>(null)
  // The first look asks the computer to look, and the next one has the answer.
  // Not during a change: it can take the API away, and the page would go with it.
  useRefresh(
    host?.helper.running && !seen.seen_at ? 4 : 20,
    restarting === null,
  )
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
  const onHost = new Map(seen.items.map((item) => [item.service, item]))
  // A service outside the stack, such as a cloud bucket, is not phlo's to restart.
  const canRestart = (service: Service) =>
    host !== null &&
    (onHost.has(service.id) || service.definition_state === 'configured')
  const going = host?.items.find((job) => !isOver(job))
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
        {going && !restarting ? <Going job={going} /> : null}
        <DataTable
          label="Services"
          rows={listed}
          rowKey={(service) => service.id}
          columns={columns({
            env,
            now,
            onHost,
            canRestart,
            restart: setRestarting,
          })}
          stacks
          empty="Services show up here once the lakehouse is started with phlo services start."
        />
      </PageBody>
      {restarting ? (
        <HostChangeDialog
          env={env}
          change={restart(restarting)}
          helperRuns={host?.helper.running ?? false}
          onClose={() => {
            setRestarting(null)
            void router.invalidate()
          }}
          onDone={() => void router.invalidate()}
        />
      ) : null}
    </>
  )
}

function Going({ job }: { job: HostJob }) {
  const { services } = job.details
  return (
    <Notice>
      {job.title}: {job.state === 'waiting' ? 'waiting' : 'going on'} now
      {Array.isArray(services) ? ` (${services.join(', ')})` : ''}.
    </Notice>
  )
}

const restart = ({ id }: Service): HostChange => ({
  kind: 'services.restart',
  details: { services: [id] },
  title: `Restart ${id}`,
  changes: [
    `${id} stops and starts again. What needs it waits or fails until it is back, mostly within a minute or two.`,
    'A run that is using it now can fail. Try such a run again afterwards.',
  ],
  stays: ['Your data, settings and passwords.', 'The other services keep on.'],
  command: `phlo services restart --service ${id}`,
  action: `Restart ${id}`,
  doing: `Restarting ${id}`,
  done: `${id} restarted. The list shows how it is doing.`,
})

const says = (service: Service) => {
  const label = serviceHealthLabel(service)
  return stateSays[label] ?? sentence(label)
}

function columns({
  env,
  now,
  onHost,
  canRestart,
  restart: open,
}: {
  env: Env
  now: string
  onHost: Map<string, HostServices['items'][number]>
  canRestart: (service: Service) => boolean
  restart: (service: Service) => void
}): Array<Column<Service>> {
  return [
    {
      key: 'service',
      head: 'Service',
      heads: true,
      width: '18%',
      cell: (service) => service.id,
      title: (service) => service.id,
    },
    {
      key: 'about',
      head: 'What it does',
      phone: 'line',
      wrap: true,
      cell: (service) => onHost.get(service.id)?.about ?? service.about ?? '',
    },
    {
      key: 'now',
      head: 'Now',
      width: '20%',
      wrap: true,
      cell: (service) => (
        <span className="flex items-baseline gap-2">
          <Dot tone={serviceHealthTone(service)} />
          <span className="min-w-0">
            {says(service)}
            {service.detail ? (
              <span className="block text-[12.5px] text-muted-foreground">
                {sentence(service.detail)}
              </span>
            ) : null}
          </span>
        </span>
      ),
    },
    {
      key: 'memory',
      head: 'Memory',
      kind: 'code',
      width: '130px',
      phone: 'hide',
      cell: (service) => {
        const seen = onHost.get(service.id)
        return seen?.memory_bytes
          ? memory(seen.memory_bytes, seen.memory_limit_bytes)
          : ''
      },
    },
    {
      key: 'since',
      head: 'Running for',
      width: '110px',
      phone: 'hide',
      cell: (service) => {
        const since = onHost.get(service.id)?.since
        return since ? lasting(since, now) : ''
      },
    },
    {
      key: 'act',
      head: <span className="sr-only">Logs and restart</span>,
      width: '150px',
      cell: (service) => (
        <span className="flex items-center justify-end gap-3">
          <Link
            to="/logs"
            search={{
              env,
              service: service.id,
              show: 'everything',
              range: '6h',
            }}
            aria-label={`Logs of ${service.id}`}
          >
            Logs
          </Link>
          {canRestart(service) ? (
            <Button
              variant="outline"
              size="sm"
              aria-label={`Restart ${service.id}`}
              onClick={() => open(service)}
            >
              Restart
            </Button>
          ) : null}
        </span>
      ),
    },
  ]
}
