/** Home: what needs someone right now, with what to do about it beside the list. */
import * as React from 'react'
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { PlusIcon, SquareTerminalIcon } from 'lucide-react'
import { z } from 'zod'
import { getUpcoming } from '@/lib/data/api/activity'
import { getWapRuns } from '@/lib/data/api/branches'
import { environmentServices, serviceHealthLabel } from '@/lib/data/api/client'
import { getHostJobs, getHostServices } from '@/lib/data/api/host'
import { getSolvedProblems } from '@/lib/data/api/problems'
import { doneWords, goingMark, leftWords, shareDone } from '@/lib/backfills'
import { homeProblems, homeTitle, homeView, solvedLately } from '@/lib/home'
import { failureMarks } from '@/lib/marks'
import { isRetrying, isStanding, missingWords, overWords } from '@/lib/reasons'
import { remember, useRemembered } from '@/lib/remembered'
import { chooseDomains, useChosenDomains } from '@/lib/domains'
import { servicesNow, troubled } from '@/lib/services'
import { lacks, readSourceKinds } from '@/lib/source-kinds'
import { linesOf, runningShort } from '@/lib/system-health'
import { clock, lasting, moment, span, useTimeZone } from '@/lib/time'
import { useNarrow } from '@/lib/use-narrow'
import { useRead } from '@/lib/use-read'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import { are, counted, number, tableName } from '@/lib/words'
import { CausePane } from '@/components/activity/cause'
import { stoppedTables } from '@/components/activity/reason'
import { BackfillPane } from '@/components/activity/backfill'
import { RunPane } from '@/components/activity/run'
import { runName } from '@/components/activity/run-list'
import { Start } from '@/components/file-tables/start'
import { ChooseGraphs } from '@/components/home/choose-graphs'
import { Day, DayInFull, DaySide, useDay } from '@/components/home/day'
import { Later } from '@/components/home/later'
import { AlertsDialog } from '@/components/host/alerts'
import { useServiceChange } from '@/components/host/service-change'
import { HealthPane } from '@/components/host/health-pane'
import { LastDay, ServicePane } from '@/components/host/service-pane'
import { servicesDown } from '@/components/phlo/nav-badges'
import {
  ProblemLine,
  faceOf,
  problemOfPick,
  problemPick,
} from '@/components/problems/line'
import { ProblemPane } from '@/components/problems/panes'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { PanelUnavailable } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { Marks, Meter, StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import {
  Block,
  Line,
  Lines,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import { IfPage } from '@/components/phlo/if-page'
import type { Steps } from '@/components/activity/cause'
import type { FailedFor, HomeView } from '@/lib/home'
import type { Activity, FailureReason, Upcoming } from '@/lib/data/api/activity'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { HostHealth, HostServices } from '@/lib/data/api/host'
import type { Person, Problem } from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'
import type { ServiceNow } from '@/lib/services'
import type { Short } from '@/lib/system-health'

type Services = ObservatoryServiceList['items']
type Held = Awaited<ReturnType<typeof getWapRuns>>['items'][number]

export const Route = createFileRoute('/_app/')({
  validateSearch: z.object({
    /** What is beside the list, such as service:trino. */
    pick: z.string().optional().catch(undefined),
    /** Opens what turns alerts on, for a link that sends someone here to do it. */
    ask: z.literal('alerts').optional().catch(undefined),
    /** Chooses what Home shows, in place of it. */
    graphs: z.literal('choose').optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  // Everything else on this page is what the menu's numbers are made of too.
  loader: async ({ deps }) => {
    const [approvals, upcoming, seen, host, solved] = await Promise.all([
      getWapRuns({ data: deps }).then(
        ({ items }) =>
          items.filter((run) => run.approval?.state === 'awaiting'),
        () => [],
      ),
      getUpcoming({ data: deps }).catch(() => null),
      getHostServices({ data: deps }).catch(() => ({
        seen_at: null,
        items: [],
      })),
      getHostJobs({ data: deps }).catch(() => null),
      getSolvedProblems({ data: deps }).then(
        ({ items }) => items,
        () => [],
      ),
    ])
    return { approvals, upcoming, seen, host, solved }
  },
  staleTime: 10_000,
  head: () => ({ meta: [{ title: 'Home · phlo' }] }),
  component: HomePage,
})

function HomePage() {
  const { env, activity, services, health, problems } =
    getRouteApi('/_app').useLoaderData()
  const { host } = Route.useLoaderData()
  const { ask, graphs } = Route.useSearch()
  // Beside every form of this page, as a link can lead here before anything was loaded.
  const [asking, setAsking] = React.useState(ask === 'alerts')
  const alerts = asking ? (
    <AlertsDialog
      env={env}
      does="on"
      helperRuns={host?.helper.running ?? false}
      onClose={() => setAsking(false)}
    />
  ) : null
  if (graphs) return <ChooseGraphs env={env} />
  if (!activity)
    return (
      <>
        <PageHeader title="Home" />
        <PageBody>
          <PanelUnavailable
            title="Runs"
            message="phlo could not read what has been running, so Home has nothing to show."
          />
        </PageBody>
        {alerts}
      </>
    )
  return (
    <>
      {isNew(activity) ? (
        <NewProject
          env={env}
          activity={activity}
          services={services}
          health={health}
        />
      ) : (
        <Home
          env={env}
          activity={activity}
          services={services}
          health={health}
          problems={problems ?? []}
        />
      )}
      {alerts}
    </>
  )
}

/** There is no table, or none has ever loaded and nothing went wrong trying to. */
const isNew = ({ tables, reasons, running }: Activity) =>
  !running.length &&
  (!tables.total || (tables.never_loaded === tables.total && !reasons.length))

function ServicesBadge({ services }: { services: Services }) {
  const down = servicesDown(services).length
  if (down) return <Badge variant="bad">{counted(down, 'service')} down</Badge>
  const stopped = environmentServices(services).filter(
    (service) => serviceHealthLabel(service) === 'stopped',
  ).length
  return stopped ? (
    <Badge>{counted(stopped, 'service')} stopped</Badge>
  ) : (
    <Badge variant="ok">All services running</Badge>
  )
}

function NewProject({
  env,
  activity,
  services,
  health,
}: {
  env: Env
  activity: Activity
  services: Services | null
  health: HostHealth | null
}) {
  useRefresh(30)
  const kinds = useRead(['source-kinds'], readSourceKinds)
  const short = health ? runningShort(health) : []
  const described = activity.tables.total
  return (
    <>
      <PageHeader
        title="Home"
        meta="New project"
        actions={
          <>
            {short.map(({ id, mark, title }) => (
              <Link key={id} to="/system-health" search={{ env, pick: id }}>
                <Badge variant={mark}>{title}</Badge>
              </Link>
            ))}
            {services ? (
              <Link to="/services" search={{ env }}>
                <ServicesBadge services={services} />
              </Link>
            ) : null}
          </>
        }
      />
      <PageBody>
        {kinds.pending ? null : (
          <Start
            env={env}
            files={!(kinds.value && lacks(kinds.value, 'csv-table'))}
          />
        )}
        {described ? (
          <p className="m-0 text-[13px] text-text-3">
            Your project already describes {counted(described, 'table')} that{' '}
            {are(described, 'has', 'have')} not been loaded.{' '}
            <Link to="/assets" search={{ env }}>
              See {are(described, 'it', 'them')}
            </Link>
          </p>
        ) : null}
      </PageBody>
    </>
  )
}

/** Whose tables Home is about, as this browser remembers it. */
function useDomains(env: Env, activity: Activity) {
  const saved = useChosenDomains(env)
  const only = useRemembered(`phlo:only-mine:${env}`, (value) => value === true)
  const known = activity.tables.domains.map((row) => row.domain)
  const chosen = saved.filter((domain) => known.includes(domain))
  return {
    known,
    chosen,
    only,
    /** Null for everyone's. */
    shown: only && chosen.length ? chosen : null,
  }
}

/** What the computer runs out of, each with its last day and what uses it. */
function healthRows(
  env: Env,
  health: HostHealth | null,
  short: Array<Short>,
  services: HostServices['items'],
  now: string,
): Array<Pickable> {
  const lines = (health?.machines ?? []).flatMap(linesOf)
  // Containers all run on the last machine, which is often the only one.
  const last = health?.machines.at(-1)
  return short
    .flatMap(({ id }) => lines.filter((line) => line.id === id))
    .map((item) => ({
      id: `health:${item.id}`,
      pane: (steps) => (
        <HealthPane
          env={env}
          line={item}
          services={item.machine.id === last?.id ? services : null}
          now={now}
          {...steps}
        />
      ),
    }))
}

/** While loads fail, the pane of their reason says more than the problem's own. */
function placeOf(
  pick: string | undefined,
  rows: Array<Pickable>,
  problems: Array<Problem>,
) {
  const linked = problems.find(({ id }) => id === problemOfPick(pick))
  const reason = `reason:${linked?.reason_id}`
  return rows.some(({ id }) => id === reason) ? reason : pick
}

type Pickable = { id: string; pane: (steps: Steps) => React.ReactNode }

function Home({
  env,
  activity,
  services,
  health,
  problems,
}: {
  env: Env
  activity: Activity
  services: Services | null
  health: HostHealth | null
  problems: Array<Problem>
}) {
  const { approvals, upcoming, seen, host, solved } = Route.useLoaderData()
  const { pick: asked } = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const now = activity.observed_at
  const all = services ? servicesNow(services, seen) : []
  const { onChange, question, asking } = useServiceChange(env, host, all)
  // What runs changes by the second, and the rest does not.
  useRefresh(activity.runs.running ? 10 : 30, !asking)
  const domains = useDomains(env, activity)
  const view = homeView(activity, domains.shown)
  const others = homeProblems(problems, domains.shown)
  const over = solvedLately(solved, domains.shown, now)
  const takers = new Map(
    // The one that goes on wins over the times before.
    [...solved.toReversed(), ...problems].map(
      ({ reason_id: reason, taker }) => [reason, taker] as const,
    ),
  )
  const wrong = troubled(all)
  const down = wrong.filter(({ mark }) => mark === 'bad').length
  const short = health ? runningShort(health) : []
  const day = {
    env,
    read: useDay(env, domains.shown),
    view,
    activity,
    services: all,
    down,
    health,
    short,
    domains: domains.shown,
    zone,
  }
  const running = activity.running.filter(
    (run) =>
      !domains.shown ||
      run.domains.some((domain) => domains.shown?.includes(domain)),
  )
  const fixed = domains.shown
    ? []
    : activity.reasons.filter((reason) => !isStanding(reason))
  const open = (id: string | undefined) =>
    void navigate({
      search: (previous) => ({ ...previous, pick: id }),
      replace: asked !== undefined,
      resetScroll: false,
    })
  const reasonPane = (reason: FailureReason): Pickable => ({
    id: `reason:${reason.id}`,
    pane: (steps) => (
      <CausePane env={env} id={reason.id} range="24h" {...steps} />
    ),
  })
  const problemPane = (id: string): Pickable => ({
    id: problemPick(id),
    pane: (steps) => <ProblemPane env={env} id={id} now={now} {...steps} />,
  })
  const rows: Array<Pickable> = [
    { id: 'day', pane: (steps) => <Day {...day} steps={steps} /> },
    ...view.problems.map(({ reason }) => reasonPane(reason)),
    ...others.map(({ id }) => problemPane(id)),
    ...wrong.map((service) => ({
      id: `service:${service.id}`,
      pane: (steps: Steps) => (
        <ServicePane
          env={env}
          service={service}
          all={all}
          jobs={host?.items ?? []}
          now={now}
          onChange={onChange}
          onPick={(id) =>
            void navigate({ to: '/services', search: { env, pick: id } })
          }
          {...steps}
        />
      ),
    })),
    ...healthRows(env, health, short, seen.items, now),
    ...approvals.map((run) => ({
      id: `approval:${run.logical_run_id}`,
      pane: (steps: Steps) => (
        <ApprovalPane env={env} run={run} zone={zone} now={now} {...steps} />
      ),
    })),
    ...running.slice(0, shownRunning).map((run) => ({
      id: runningId(run),
      pane: (steps: Steps) =>
        run.backfill ? (
          <BackfillPane env={env} id={run.backfill.id} {...steps} />
        ) : (
          <RunPane env={env} id={run.run_id} {...steps} />
        ),
    })),
    ...over.map(({ id }) => problemPane(id)),
    ...fixed.map(reasonPane),
  ]
  const pick = placeOf(asked, rows, problems)
  // A link leads to any problem, also to one that was over long ago.
  const linked = problemOfPick(pick)
  if (linked && !rows.some(({ id }) => id === pick))
    rows.push(problemPane(linked))
  const needs =
    view.problems.length +
    others.length +
    wrong.length +
    short.length +
    approvals.length
  // What someone picked can be over by now.
  const chosen = rows.some(({ id }) => id === pick)
  const picking = usePicked(
    rows,
    ({ id }) => id,
    chosen ? pick : rows[needs ? 1 : 0].id,
    open,
  )
  const line = (id: string) => ({
    picked: picking.id === id,
    onPick: () => open(id),
  })
  return (
    <>
      <HomeHeader
        env={env}
        domains={domains}
        says={homeTitle(view, down, short, others.length)}
      />
      <Split
        name="home"
        picked={chosen}
        side="slim"
        list={
          <>
            {domains.only ? (
              <ListPad className="border-b border-line">
                <DomainChoice
                  env={env}
                  known={domains.known}
                  chosen={domains.chosen}
                  open={!domains.chosen.length}
                />
              </ListPad>
            ) : null}
            <div className="@max-two/page:hidden">
              <PickLines label="The day">
                <PickLine
                  mark={<StateMark tone="none" />}
                  title="The last 24 hours"
                  when={counted(
                    Object.values(activity.runs).reduce((a, b) => a + b, 0),
                    'run',
                  )}
                  {...line('day')}
                >
                  Your metrics, what was loaded and what ran
                </PickLine>
              </PickLines>
            </div>
            <ListStrip title="Needs someone">{number(needs)}</ListStrip>
            {needs ? (
              <NeedsSomeone
                failures={view.problems}
                others={others}
                services={wrong}
                short={short}
                approvals={approvals}
                takers={takers}
                activity={activity}
                zone={zone}
                line={line}
                picked={picking.id}
              />
            ) : (
              <ListPad>
                <Said>Nothing. phlo says so here when something does.</Said>
              </ListPad>
            )}
            <RunningNow
              env={env}
              runs={running}
              waiting={activity.runs.waiting}
              line={line}
            />
            <Over
              problems={over}
              reasons={fixed}
              takers={takers}
              zone={zone}
              now={now}
              line={line}
            />
            <TeamsBehind env={env} view={view} />
            <Later
              env={env}
              // Each of these is in the list above.
              view={others.length ? { ...view, late: 0 } : view}
              tables={activity.tables}
              domains={domains.shown}
              helperRuns={host?.helper.running ?? false}
            />
            <ComingUp env={env} upcoming={upcoming} zone={zone} />
            <OnPhones>
              <DayInFull {...day} />
            </OnPhones>
          </>
        }
        detail={
          <Beside always={<DaySide {...day} />} alone={picking.id === 'day'}>
            {picking.row ? (
              <React.Fragment key={picking.row.id}>
                {picking.row.pane({
                  previous: picking.previous,
                  next: picking.next,
                  onBack: () => open(undefined),
                })}
              </React.Fragment>
            ) : null}
          </Beside>
        }
      />
      {question}
    </>
  )
}

function HomeHeader({
  env,
  domains,
  says,
}: {
  env: Env
  domains: ReturnType<typeof useDomains>
  says: React.ReactNode
}) {
  return (
    <PageHeader
      title="Home"
      views={
        domains.known.length > 1 ? (
          <Segmented
            aria-label="Whose tables to show"
            value={domains.only ? 'mine' : 'everyone'}
            onValueChange={(value) =>
              remember(`phlo:only-mine:${env}`, value === 'mine')
            }
            options={[
              { value: 'everyone', label: 'Everyone' },
              { value: 'mine', label: 'My domains' },
            ]}
          />
        ) : null
      }
      meta={says}
      actions={
        <>
          <IfPage name="query">
            <Link
              to="/query"
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              <SquareTerminalIcon /> Write a query
            </Link>
          </IfPage>
          <Link to="/sources" search={{ env }} className={buttonVariants()}>
            <PlusIcon /> Add data
          </Link>
        </>
      }
    />
  )
}

function NeedsSomeone({
  failures,
  others,
  services,
  short,
  approvals,
  takers,
  activity,
  zone,
  line,
  picked,
}: {
  failures: Array<FailedFor>
  others: Array<Problem>
  services: ReturnType<typeof troubled>
  short: ReturnType<typeof runningShort>
  approvals: Array<Held>
  /** Who is on what loads fail for, by the id of the reason. */
  takers: ReadonlyMap<string | null, Person | null>
  activity: Activity
  zone: string
  line: LineOf
  picked: string | undefined
}) {
  const now = activity.observed_at
  return (
    <PickLines label="Needs someone">
      {failures.map((problem) => (
        <FailureLine
          key={problem.reason.id}
          problem={problem}
          activity={activity}
          zone={zone}
          who={faceOf(takers.get(problem.reason.id))}
          {...line(`reason:${problem.reason.id}`)}
        />
      ))}
      <OtherProblems
        problems={others}
        zone={zone}
        now={now}
        line={line}
        picked={picked}
      />
      {services.map((service) => (
        <ServiceLine
          key={service.id}
          service={service}
          zone={zone}
          now={now}
          {...line(`service:${service.id}`)}
        />
      ))}
      {short.map(({ id, mark, title, says }) => (
        <PickLine
          key={id}
          mark={<StateMark tone={mark} />}
          title={title}
          {...line(`health:${id}`)}
        >
          {says}
        </PickLine>
      ))}
      {approvals.map((run) => (
        <PickLine
          key={run.logical_run_id}
          mark={<StateMark tone="warn" />}
          title="A load is waiting for approval"
          when={lasting(run.approval?.requested_at ?? run.created_at, now)}
          {...line(`approval:${run.logical_run_id}`)}
        >
          {approvalSays(run)}
        </PickLine>
      ))}
    </PickLines>
  )
}

/** What only a small screen shows below the list, since it has no room beside it. */
function OnPhones({ children }: { children: React.ReactNode }) {
  return useNarrow() ? <div className="@container">{children}</div> : null
}

/** What is picked, and what a wide screen always shows next to it. */
function Beside({
  always,
  alone,
  children,
}: {
  always: React.ReactNode
  /** Show that below what is picked where there is no room next to it. */
  alone: boolean
  children: React.ReactNode
}) {
  return (
    <div className="grid min-h-full content-start @min-[1300px]:grid-cols-[minmax(0,1fr)_500px] @min-[1300px]:content-stretch">
      <div className="@container min-w-0">{children}</div>
      <div
        className={cn(
          '@container min-w-0 @min-[1300px]:block @min-[1300px]:border-l @min-[1300px]:border-line',
          !alone && 'hidden',
        )}
      >
        {always}
      </div>
    </div>
  )
}

type LineProps = { picked: boolean; onPick: () => void }
type LineOf = (id: string) => LineProps

type Running = Activity['running'][number]

/** A load of many days stays picked while it goes from one day to the next. */
const runningId = ({ run_id, backfill }: Running) =>
  backfill ? `load:${backfill.id}` : `run:${run_id}`

const shownRunning = 6

/** What is being loaded, and how far that is. Those slower than usual come first. */
function RunningNow({
  env,
  runs,
  waiting,
  line,
}: {
  env: Env
  runs: Array<Running>
  /** How many wait for their turn, whoever's they are. */
  waiting: number
  line: LineOf
}) {
  const more = runs.length - shownRunning
  return (
    <>
      <ListStrip title="Running now">
        {waiting ? (
          <Link to="/runs" search={{ env, state: 'waiting' }}>
            {number(waiting)} waiting
          </Link>
        ) : null}
        {number(runs.length)}
      </ListStrip>
      {runs.length ? (
        <PickLines label="Running now">
          {runs.slice(0, shownRunning).map((run) => (
            <PickLine
              key={runningId(run)}
              mark={<StateMark tone={runningMark(run)} />}
              title={runName({ ...run, job_id: 'A job' })}
              marks={
                run.backfill ? (
                  <Meter share={shareDone(run.backfill)} tone="now" />
                ) : null
              }
              when={span(run.elapsed_seconds)}
              {...line(runningId(run))}
            >
              {runningSays(run)}
            </PickLine>
          ))}
        </PickLines>
      ) : (
        <ListPad>
          <Said>Nothing right now.</Said>
        </ListPad>
      )}
      {more > 0 ? (
        <ListPad>
          <Link to="/runs" search={{ env, state: 'running' }}>
            {counted(more, 'more run')}
          </Link>
        </ListPad>
      ) : null}
    </>
  )
}

const runningMark = ({ slow, backfill }: Running) =>
  backfill ? goingMark(backfill) : slow ? 'warn' : 'now'

function runningSays({ backfill, slow, usual_seconds: usual, doing }: Running) {
  if (backfill) {
    const left = leftWords(backfill)
    return `${doneWords(backfill)}${left ? `, ${left} left` : ''}`
  }
  const than =
    usual === null
      ? ''
      : slow
        ? `Slower than the usual ${span(usual)}.`
        : `Usually ${span(usual)}.`
  return [than, doing].filter(Boolean).join(' ')
}

const shownOthers = 20

/** What needs someone though no load failed, such as a check, a late table or a report. */
function OtherProblems({
  problems,
  picked,
  line,
  ...at
}: {
  problems: Array<Problem>
  picked: string | undefined
  zone: string
  now: string
  line: LineOf
}) {
  const [all, setAll] = React.useState(false)
  const more = problems.length - shownOthers
  const shown = problems.filter(
    ({ id }, index) => all || index < shownOthers || problemPick(id) === picked,
  )
  return (
    <>
      {shown.map((problem) => (
        <ProblemLine
          key={problem.id}
          problem={problem}
          {...at}
          {...line(problemPick(problem.id))}
        />
      ))}
      {more > 0 ? (
        <li className="border-b border-line-soft px-3 py-1.5">
          <Button variant="link" onClick={() => setAll((before) => !before)}>
            {all ? 'Show fewer' : `Show ${number(more)} more`}
          </Button>
        </li>
      ) : null}
    </>
  )
}

function Over({
  problems,
  reasons,
  takers,
  zone,
  now,
  line,
}: {
  problems: Array<Problem>
  reasons: Array<FailureReason>
  takers: Map<string | null, Problem['taker']>
  zone: string
  now: string
  line: LineOf
}) {
  if (!reasons.length && !problems.length) return null
  return (
    <>
      <ListStrip title="Over in the last 24 hours">
        {number(reasons.length + problems.length)}
      </ListStrip>
      <PickLines label="Over in the last 24 hours">
        {problems.map((problem) => (
          <ProblemLine
            key={problem.id}
            problem={problem}
            zone={zone}
            now={now}
            {...line(problemPick(problem.id))}
          />
        ))}
        {reasons.map((reason) => (
          <PickLine
            key={reason.id}
            mark={<StateMark tone={reason.replaced_count ? 'warn' : 'ok'} />}
            title={reason.title}
            who={faceOf(takers.get(reason.id))}
            when={lasting(reason.last_failed_at, now)}
            {...line(`reason:${reason.id}`)}
          >
            {counted(reason.run_count, 'run')} failed. {overWords(reason)}
          </PickLine>
        ))}
      </PickLines>
    </>
  )
}

function FailureLine({
  problem: { reason, stopped, files, domains, jobs },
  activity,
  zone,
  ...line
}: LineProps & {
  problem: FailedFor
  activity: Activity
  zone: string
  who: React.ComponentProps<typeof PickLine>['who']
}) {
  const now = activity.observed_at
  const what = [
    stopped
      ? `${stoppedTables(reason, stopped, files, domains)} ${are(stopped)} behind`
      : '',
    jobs.length ? `${counted(jobs.length, 'job')} stopped` : '',
  ].filter(Boolean)
  return (
    <PickLine
      mark={<StateMark tone={isRetrying(reason) ? 'now' : 'bad'} />}
      title={reason.title}
      marks={
        <Marks
          label={`Failures in the last 24 hours: ${counted(reason.run_count, 'run')}`}
          marks={failureMarks(
            reason.buckets,
            { since: activity.buckets_since, seconds: activity.bucket_seconds },
            zone,
          )}
        />
      }
      when={lasting(reason.last_failed_at, now)}
      {...line}
    >
      {what.join(', ')}. {counted(reason.run_count, 'run')} failed since{' '}
      {moment(reason.first_failed_at, zone, now)}.
      {reason.missing_count && stopped === reason.stopped_count
        ? ` Still missing: ${missingWords(reason)}.`
        : ''}
    </PickLine>
  )
}

function ServiceLine({
  service,
  zone,
  now,
  ...line
}: LineProps & { service: ServiceNow; zone: string; now: string }) {
  const { id, mark, says, detail, host } = service
  return (
    <PickLine
      mark={<StateMark tone={mark} />}
      title={`${id}: ${says.toLowerCase()}`}
      marks={host ? <LastDay host={host} zone={zone} now={now} /> : null}
      {...line}
    >
      {detail ?? service.about}
    </PickLine>
  )
}

function ApprovalPane({
  env,
  run,
  zone,
  now,
  ...steps
}: Steps & { env: Env; run: Held; zone: string; now: string }) {
  return (
    <>
      <PickHeader
        mark={<StateMark tone="warn" />}
        title="A load is waiting for approval"
        {...steps}
        actions={
          <Link
            to="/checked-first"
            search={{ env }}
            className={buttonVariants()}
          >
            Review it
          </Link>
        }
      >
        {approvalSays(run)} Nothing is published until someone says yes.
      </PickHeader>
      <Block title="The load">
        <Facts
          keyWidth={96}
          items={[
            [
              'Asked for',
              moment(run.approval?.requested_at ?? run.created_at, zone, now),
            ],
            [
              'Tables',
              heldTables(run).map(tableName).join(', ') || 'Not known',
            ],
            [
              'Run',
              <span key="run" className="font-mono text-[12.5px]">
                {run.logical_run_id}
              </span>,
            ],
          ]}
        />
      </Block>
    </>
  )
}

const heldTables = (run: Held) =>
  (run.approval?.required_by ?? [])
    .filter((item) => item.startsWith('asset:'))
    .map((item) => item.slice('asset:'.length))

function approvalSays(run: Held) {
  const tables = heldTables(run).map(tableName)
  return tables.length
    ? `New data for ${tables.slice(0, 3).join(', ')} is ready and checked.`
    : 'New data is ready and checked.'
}

const shownDomains = 8

function TeamsBehind({ env, view }: { env: Env; view: HomeView }) {
  const behind = view.rows
    .map((row) => ({ ...row, behind: row.stopped + row.late }))
    .filter((row) => row.behind)
    .sort((a, b) => b.behind - a.behind)
  if (!behind.length) return null
  const calm = view.rows.length - behind.length
  const more = behind.length - shownDomains
  return (
    <>
      <ListStrip title="Tables behind, by domain">
        {number(view.stopped + view.late)} of {number(view.total)}
      </ListStrip>
      <Lines label="Tables behind, by domain" lined>
        {behind.slice(0, shownDomains).map((row) => (
          <Line
            key={row.domain}
            aside={`${number(row.behind)} of ${number(row.tables)}`}
          >
            <Link
              to="/assets"
              search={{ env, domain: row.domain, state: 'attention' }}
              title={row.domain}
              className="text-foreground hover:text-link"
            >
              {row.domain}
            </Link>
          </Line>
        ))}
        {more > 0 ? (
          <Line>
            <Link to="/assets" search={{ env, state: 'attention' }}>
              {counted(more, 'more domain')}
            </Link>
          </Line>
        ) : calm ? (
          <Line aside="None">
            The other {calm === 1 ? 'domain' : `${number(calm)} domains`}
          </Line>
        ) : null}
      </Lines>
    </>
  )
}

function ComingUp({
  env,
  upcoming,
  zone,
}: {
  env: Env
  upcoming: Upcoming | null
  zone: string
}) {
  const turns = upcoming?.turns ?? []
  return (
    <>
      <ListStrip title="Coming up">
        {upcoming?.count
          ? `${number(upcoming.count)} by ${clock(upcoming.until, zone)}`
          : null}
      </ListStrip>
      <ListPad>
        {turns.length ? (
          <Facts
            keyWidth={56}
            items={turns.map(({ at, count, names }) => [
              <span key="at" className="tabular-nums">
                {clock(at, zone)}
              </span>,
              <span
                key="names"
                title={names.join(', ')}
                className="block truncate font-mono text-[12.5px]"
              >
                {count > 1 ? (
                  <span className="mr-2 font-sans text-[13px]">
                    {counted(count, 'update')}
                  </span>
                ) : null}
                <span className={cn(count > 1 && 'text-muted-foreground')}>
                  {names.map(tableName).join(', ')}
                </span>
              </span>,
            ])}
          />
        ) : (
          <Said>
            {!upcoming
              ? 'The schedules could not be read.'
              : 'Nothing in the next hour.'}
            {upcoming?.paused ? (
              <>
                {' '}
                <Link to="/jobs" search={{ env }}>
                  {counted(upcoming.paused, 'schedule')} {are(upcoming.paused)}{' '}
                  switched off
                </Link>
                .
              </>
            ) : null}
          </Said>
        )}
      </ListPad>
    </>
  )
}

function DomainChoice({
  env,
  known,
  chosen,
  open,
}: {
  env: Env
  known: Array<string>
  chosen: Array<string>
  open: boolean
}) {
  const names = known.toSorted((a, b) => a.localeCompare(b))
  return (
    <Fold
      open={open || undefined}
      title={
        chosen.length
          ? `Your domains: ${chosen.join(', ')}`
          : 'Choose your domains. This browser remembers them.'
      }
      framed
    >
      <div className="mt-3 flex flex-wrap gap-2">
        {names.map((domain) => {
          const on = chosen.includes(domain)
          return (
            <Button
              variant="chip"
              key={domain}
              aria-pressed={on}
              onClick={() =>
                chooseDomains(
                  env,
                  on
                    ? chosen.filter((item) => item !== domain)
                    : [...chosen, domain],
                )
              }
            >
              {domain}
            </Button>
          )
        })}
      </div>
    </Fold>
  )
}
