/** The services this lakehouse runs on, and how one of them is doing beside the list. */
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { z } from 'zod'
import { getActivityLogs } from '@/lib/data/api/activity'
import { getHostJobs, getHostServices } from '@/lib/data/api/host'
import { memoryShare, servicesNow } from '@/lib/services'
import { useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { memory, number } from '@/lib/words'
import { LogLines } from '@/components/activity/run-lines'
import { GoingOn } from '@/components/host/going-on'
import { HelperGone } from '@/components/host/not-seen'
import { useServiceChange } from '@/components/host/service-change'
import {
  ChangeFacts,
  LastDay,
  ServicePane,
} from '@/components/host/service-pane'
import { PageBody, PageHeader } from '@/components/phlo/page'
import {
  EmptyState,
  PageSkeleton,
  PanelUnavailable,
} from '@/components/phlo/states'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  BackToList,
  ListPad,
  ListStrip,
  Split,
  usePicked,
} from '@/components/ui/split'
import { DataTable, RowButton } from '@/components/ui/table'
import type { Column } from '@/components/ui/table'
import type { ServiceNow } from '@/lib/services'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/services')({
  validateSearch: z.object({
    /** The service beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [seen, host] = await Promise.all([
      getHostServices({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { seen, host, now: new Date().toISOString() }
  },
  staleTime: 5_000,
  head: () => ({ meta: [{ title: 'Services · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ServicesPage,
})

function ServicesPage() {
  const { services } = getRouteApi('/_app').useLoaderData()
  const { seen, host, now } = Route.useLoaderData()
  const { env, pick } = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const listed = services ? servicesNow(services, seen) : []
  const { onChange, dialog, going } = useServiceChange(env, host, listed)
  // The first look asks the computer to look, and the next one has the answer.
  useRefresh(host?.helper.running && !seen.seen_at ? 4 : 20, !going)
  const open = (id: string) =>
    void navigate({
      search: (previous) => ({ ...previous, pick: id }),
      replace: pick !== undefined,
      resetScroll: false,
    })
  const back = () =>
    void navigate({
      search: (previous) => ({ ...previous, pick: undefined }),
    })
  const picking = usePicked(listed, ({ id }) => id, pick, open)
  if (!services)
    return (
      <>
        <PageHeader title="Services" />
        <PageBody>
          <PanelUnavailable
            title="Services"
            message="phlo could not ask how the services are doing."
          />
        </PageBody>
      </>
    )
  const jobs = host?.items ?? []
  return (
    <>
      <PageHeader title="Services" meta={counted(listed)} />
      <Split
        name="services"
        picked={pick !== undefined}
        list={
          <>
            {going ? null : <GoingOn jobs={jobs} strip />}
            {host && !host.helper.running ? <HelperGone /> : null}
            <DataTable
              label="Services"
              frameless
              stacks
              rows={listed}
              rowKey={({ id }) => id}
              isSelected={({ id }) => id === picking.id}
              columns={columns(zone, now, picking.id, open)}
              empty="Services show up here once the lakehouse is started with phlo services start."
            />
            {jobs.length ? (
              <>
                <ListStrip title="Changed lately" />
                <ListPad>
                  <ChangeFacts jobs={jobs.slice(0, 5)} zone={zone} now={now} />
                </ListPad>
              </>
            ) : null}
            <Newest env={env} zone={zone} known={listed.map(({ id }) => id)} />
          </>
        }
        detail={
          picking.row ? (
            <ServicePane
              key={picking.row.id}
              env={env}
              service={picking.row}
              all={listed}
              jobs={jobs}
              now={now}
              onChange={onChange}
              onPick={open}
              previous={picking.previous}
              next={picking.next}
              onBack={back}
            />
          ) : (
            <ListPad>
              <BackToList onBack={back} />
              <EmptyState title="Nothing to show">
                {pick
                  ? `There is no service called ${pick} here.`
                  : 'No services are watched.'}
              </EmptyState>
            </ListPad>
          )
        }
      />
      {dialog}
    </>
  )
}

/** Like "7 of 9 working, 1 stopped". */
function counted(services: Array<ServiceNow>) {
  if (!services.length) return undefined
  const working = services.filter(({ mark }) => mark === 'ok').length
  const stopped = services.filter((service) => service.stopped).length
  const says = `${number(working)} of ${number(services.length)} working`
  return stopped ? `${says}, ${number(stopped)} stopped` : says
}

const columns = (
  zone: string,
  now: string,
  picked: string | undefined,
  onPick: (id: string) => void,
): Array<Column<ServiceNow>> => [
  {
    key: 'service',
    head: 'Service',
    heads: true,
    title: ({ id, about }) => [id, about].filter(Boolean).join(': '),
    className: '@max-two/page:flex-1',
    cell: ({ id }) => (
      <RowButton
        onClick={() => onPick(id)}
        aria-current={id === picked ? 'true' : undefined}
      >
        {id}
      </RowButton>
    ),
  },
  {
    key: 'now',
    head: 'State',
    width: '108px',
    title: ({ detail }) => detail ?? undefined,
    className: ({ mark }) => mark === 'bad' && 'text-bad-text',
    cell: ({ mark, says }) => (
      <span className="flex min-w-0 items-center gap-2">
        <StateMark tone={mark} />
        <span className="truncate">{says}</span>
      </span>
    ),
  },
  {
    key: 'day',
    head: 'Last 24 hours',
    width: '134px',
    phone: 'hide',
    cell: ({ host }) =>
      host ? <LastDay host={host} zone={zone} now={now} /> : null,
  },
  {
    key: 'memory',
    head: 'Memory',
    width: '70px',
    kind: 'number',
    hint: 'Of what it may use, or how much where it has no limit',
    title: ({ host }) =>
      host?.memory_bytes
        ? memory(host.memory_bytes, host.memory_limit_bytes)
        : undefined,
    className: ({ host }) => host?.close_to_limit === true && 'text-warn-ink',
    cell: ({ host }) => {
      const share = memoryShare(host)
      if (share !== null) return `${share}%`
      return host?.memory_bytes ? memory(host.memory_bytes, null) : ''
    },
  },
]

/** The latest errors and warnings that the services wrote. */
function Newest({
  env,
  zone,
  known,
}: {
  env: Env
  zone: string
  known: Array<string>
}) {
  const read = useRead(['service-problems', env], () =>
    getActivityLogs({
      data: { env, hours: 24, level: 'problems', limit: 200 },
    }),
  )
  const found = (read.value?.entries ?? []).filter(
    ({ origin }) => origin === 'service',
  )
  if (!known.length) return null
  return (
    <>
      <ListStrip title="Newest problems in the logs">
        <Link to="/logs" search={{ env, range: '24h', show: 'unusual' }}>
          All logs
        </Link>
      </ListStrip>
      {found.length ? (
        <div className="py-1.5">
          <LogLines
            label="Newest problems in the logs"
            zone={zone}
            lines={found.slice(0, 8).map((entry, index) => ({
              key: index,
              at: entry.at,
              level: entry.level,
              text: entry.text,
              from: entry.source,
            }))}
          />
        </div>
      ) : (
        <ListPad>
          <Ready read={read} lines={3}>
            {() => <Said>None in the last 24 hours.</Said>}
          </Ready>
        </ListPad>
      )}
    </>
  )
}
