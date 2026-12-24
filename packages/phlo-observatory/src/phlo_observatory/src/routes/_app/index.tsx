/** Home: what needs someone right now, with what to do about it beside the list. */
import * as React from 'react'
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { PlusIcon, SquareTerminalIcon } from 'lucide-react'
import { z } from 'zod'
import { getUpcoming } from '@/lib/data/api/activity'
import { getWapRuns } from '@/lib/data/api/branches'
import { getHostJobs, getHostServices } from '@/lib/data/api/host'
import { homeRest, homeTitle, homeView } from '@/lib/home'
import { failureMarks } from '@/lib/marks'
import { isRetrying, isStanding, overWords } from '@/lib/reasons'
import { remember, useRemembered } from '@/lib/remembered'
import { servicesNow, troubled } from '@/lib/services'
import { ago, clock, moment, span, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import { are, counted, number, tableName, teamName } from '@/lib/words'
import { CausePane } from '@/components/activity/cause'
import { stoppedTables } from '@/components/activity/reason'
import { RunPane } from '@/components/activity/run'
import { runName } from '@/components/activity/run-list'
import { TableListButton } from '@/components/activity/table-list'
import { Start } from '@/components/file-tables/start'
import { useRestart } from '@/components/host/restart'
import { LastDay, ServicePane } from '@/components/host/service-pane'
import { servicesDown } from '@/components/phlo/nav-badges'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { PanelUnavailable } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { Button, buttonVariants } from '@/components/ui/button'
import { Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { Marks, StateMark } from '@/components/ui/marks'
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
import type { Steps } from '@/components/activity/cause'
import type { HomeView, Problem } from '@/lib/home'
import type { Activity, FailureReason, Upcoming } from '@/lib/data/api/activity'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { Env } from '@/lib/data/types'
import type { ServiceNow } from '@/lib/services'

type Services = ObservatoryServiceList['items']
type Held = Awaited<ReturnType<typeof getWapRuns>>['items'][number]

export const Route = createFileRoute('/_app/')({
  validateSearch: z.object({
    /** What is beside the list, such as service:trino. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  // Everything else on this page is what the menu's numbers are made of too.
  loader: async ({ deps }) => {
    const [approvals, upcoming, seen, host] = await Promise.all([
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
    ])
    return { approvals, upcoming, seen, host }
  },
  staleTime: 10_000,
  head: () => ({ meta: [{ title: 'Home · phlo' }] }),
  component: HomePage,
})

const parseTeams = (stored: unknown) =>
  Array.isArray(stored)
    ? stored.filter((team): team is string => typeof team === 'string')
    : []

function HomePage() {
  const { env, activity, services, workspaceFeatures } =
    getRouteApi('/_app').useLoaderData()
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
      </>
    )
  return isNew(activity) ? (
    <NewProject env={env} activity={activity} services={services} />
  ) : (
    <Home
      env={env}
      activity={activity}
      services={services}
      canAsk={workspaceFeatures?.query !== false}
    />
  )
}

/** There is no table, or none has ever loaded and nothing went wrong trying to. */
const isNew = ({ tables, reasons, running }: Activity) =>
  !running.length &&
  (!tables.total || (tables.never_loaded === tables.total && !reasons.length))

function NewProject({
  env,
  activity,
  services,
}: {
  env: Env
  activity: Activity
  services: Services | null
}) {
  useRefresh(30)
  const down = services ? servicesDown(services) : []
  const described = activity.tables.total
  return (
    <>
      <PageHeader
        title="Home"
        meta="New project"
        actions={
          services ? (
            <Link to="/services" search={{ env }}>
              <Badge variant={down.length ? 'bad' : 'ok'}>
                {down.length
                  ? `${counted(down.length, 'service')} down`
                  : 'All services running'}
              </Badge>
            </Link>
          ) : undefined
        }
      />
      <PageBody>
        <Start env={env} />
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
function useTeams(env: Env, activity: Activity) {
  const saved = useRemembered(`phlo:teams:${env}`, parseTeams)
  const only = useRemembered(`phlo:only-mine:${env}`, (value) => value === true)
  const known = activity.tables.teams.map((row) => row.team)
  const chosen = saved.filter((team) => known.includes(team))
  return {
    known,
    chosen,
    only,
    /** Null for everyone's. */
    shown: only && chosen.length ? chosen : null,
  }
}

type Pickable = { id: string; pane: (steps: Steps) => React.ReactNode }

function Home({
  env,
  activity,
  services,
  canAsk,
}: {
  env: Env
  activity: Activity
  services: Services | null
  canAsk: boolean
}) {
  const { approvals, upcoming, seen, host } = Route.useLoaderData()
  const { pick } = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  const now = activity.observed_at
  const { restart, dialog, going } = useRestart(env, host)
  useRefresh(30, !going)
  const teams = useTeams(env, activity)
  const view = homeView(activity, teams.shown)
  const all = services ? servicesNow(services, seen) : []
  const wrong = troubled(all)
  const slow = teams.shown ? [] : activity.running.filter((run) => run.slow)
  const fixed = teams.shown
    ? []
    : activity.reasons.filter((reason) => !isStanding(reason))
  const open = (id: string | undefined) =>
    void navigate({
      search: (previous) => ({ ...previous, pick: id }),
      replace: pick !== undefined,
      resetScroll: false,
    })
  const reasonPane = (reason: FailureReason): Pickable => ({
    id: `reason:${reason.id}`,
    pane: (steps) => (
      <CausePane env={env} id={reason.id} range="24h" {...steps} />
    ),
  })
  const rows: Array<Pickable> = [
    ...view.problems.map(({ reason }) => reasonPane(reason)),
    ...wrong.map((service) => ({
      id: `service:${service.id}`,
      pane: (steps: Steps) => (
        <ServicePane
          env={env}
          service={service}
          all={all}
          jobs={host?.items ?? []}
          now={now}
          onRestart={restart}
          onPick={(id) =>
            void navigate({ to: '/services', search: { env, pick: id } })
          }
          {...steps}
        />
      ),
    })),
    ...approvals.map((run) => ({
      id: `approval:${run.logical_run_id}`,
      pane: (steps: Steps) => (
        <ApprovalPane env={env} run={run} zone={zone} now={now} {...steps} />
      ),
    })),
    ...slow.map((run) => ({
      id: `run:${run.run_id}`,
      pane: (steps: Steps) => <RunPane env={env} id={run.run_id} {...steps} />,
    })),
    ...fixed.map(reasonPane),
  ]
  const picking = usePicked(rows, ({ id }) => id, pick, open)
  const line = (id: string) => ({
    picked: picking.id === id,
    onPick: () => open(id),
  })
  const needs = view.problems.length + wrong.length + approvals.length
  return (
    <>
      <PageHeader
        title="Home"
        views={
          teams.known.length > 1 ? (
            <Segmented
              aria-label="Whose tables to show"
              value={teams.only ? 'mine' : 'everyone'}
              onValueChange={(value) =>
                remember(`phlo:only-mine:${env}`, value === 'mine')
              }
              options={[
                { value: 'everyone', label: 'Everyone' },
                { value: 'mine', label: 'My teams' },
              ]}
            />
          ) : null
        }
        meta={homeTitle(
          view,
          wrong.filter(({ mark }) => mark === 'bad').length,
        )}
        actions={
          <>
            {canAsk ? (
              <Link
                to="/query"
                search={{ env }}
                className={buttonVariants({ variant: 'outline' })}
              >
                <SquareTerminalIcon /> Ask a question
              </Link>
            ) : null}
            <Link to="/sources" search={{ env }} className={buttonVariants()}>
              <PlusIcon /> Add data
            </Link>
          </>
        }
      />
      <Split
        picked={pick !== undefined && picking.row !== undefined}
        list={
          <>
            {teams.only ? (
              <ListPad className="border-b border-line">
                <TeamChoice
                  env={env}
                  known={teams.known}
                  chosen={teams.chosen}
                  open={!teams.chosen.length}
                />
              </ListPad>
            ) : null}
            <ListStrip title="Needs someone">{number(needs)}</ListStrip>
            {needs ? (
              <PickLines label="Needs someone">
                {view.problems.map((problem) => (
                  <ProblemLine
                    key={problem.reason.id}
                    problem={problem}
                    activity={activity}
                    zone={zone}
                    {...line(`reason:${problem.reason.id}`)}
                  />
                ))}
                {wrong.map((service) => (
                  <ServiceLine
                    key={service.id}
                    service={service}
                    zone={zone}
                    now={now}
                    {...line(`service:${service.id}`)}
                  />
                ))}
                {approvals.map((run) => (
                  <PickLine
                    key={run.logical_run_id}
                    mark={<StateMark tone="warn" />}
                    title="A load is waiting for approval"
                    when={ago(
                      run.approval?.requested_at ?? run.created_at,
                      now,
                    )}
                    {...line(`approval:${run.logical_run_id}`)}
                  >
                    {approvalSays(run)}
                  </PickLine>
                ))}
              </PickLines>
            ) : (
              <ListPad>
                <Said>Nothing. phlo says so here when something does.</Said>
              </ListPad>
            )}
            {slow.length ? (
              <>
                <ListStrip title="Slower than usual">
                  {number(slow.length)}
                </ListStrip>
                <PickLines label="Slower than usual">
                  {slow.map((run) => (
                    <PickLine
                      key={run.run_id}
                      mark={<StateMark tone="now" />}
                      title={runName({ ...run, job_id: 'A job' })}
                      when={span(run.elapsed_seconds)}
                      {...line(`run:${run.run_id}`)}
                    >
                      {run.usual_seconds === null
                        ? ''
                        : `Usually ${span(run.usual_seconds)}. `}
                      {run.doing}
                    </PickLine>
                  ))}
                </PickLines>
              </>
            ) : null}
            {fixed.length ? (
              <>
                <ListStrip title="Over in the last 24 hours">
                  {number(fixed.length)}
                </ListStrip>
                <PickLines label="Over in the last 24 hours">
                  {fixed.map((reason) => (
                    <PickLine
                      key={reason.id}
                      mark={<StateMark tone="ok" />}
                      title={reason.title}
                      when={ago(reason.last_failed_at, now)}
                      {...line(`reason:${reason.id}`)}
                    >
                      {counted(reason.run_count, 'run')} failed.{' '}
                      {overWords(reason)}
                    </PickLine>
                  ))}
                </PickLines>
              </>
            ) : null}
            <TeamsBehind env={env} view={view} />
            <Later
              env={env}
              view={view}
              unowned={teams.shown ? 0 : activity.tables.without_owner}
              teams={teams.shown ?? undefined}
            />
            <ComingUp env={env} upcoming={upcoming} zone={zone} />
          </>
        }
        detail={
          picking.row ? (
            <React.Fragment key={picking.row.id}>
              {picking.row.pane({
                previous: picking.previous,
                next: picking.next,
                onBack: () => open(undefined),
              })}
            </React.Fragment>
          ) : (
            <Calm env={env} view={view} activity={activity} services={all} />
          )
        }
      />
      {dialog}
    </>
  )
}

type LineProps = { picked: boolean; onPick: () => void }

function ProblemLine({
  problem: { reason, stopped, files, jobs },
  activity,
  zone,
  ...line
}: LineProps & { problem: Problem; activity: Activity; zone: string }) {
  const now = activity.observed_at
  const what = [
    stopped
      ? `${stoppedTables(reason, stopped, files)} ${are(stopped)} behind`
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
      when={ago(reason.last_failed_at, now)}
      {...line}
    >
      {what.join(', ')}. {counted(reason.run_count, 'run')} failed since{' '}
      {moment(reason.first_failed_at, zone, now)}.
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

/** Nothing needs anyone: how the rest is. */
function Calm({
  env,
  view,
  activity,
  services,
}: {
  env: Env
  view: HomeView
  activity: Activity
  services: Array<ServiceNow>
}) {
  const { worked, running, waiting } = activity.runs
  const working = services.filter(({ mark }) => mark === 'ok').length
  return (
    <>
      <PickHeader mark={<StateMark tone="ok" />} title={homeTitle(view, 0)}>
        {homeRest(view)}
      </PickHeader>
      <Block title="The last 24 hours">
        <Facts
          keyWidth={96}
          items={[
            [
              'Runs',
              <Link key="runs" to="/runs" search={{ env }}>
                {number(worked)} worked, {number(running)} running
                {waiting ? `, ${number(waiting)} waiting` : ''}
              </Link>,
            ],
            [
              'Tables',
              <Link key="tables" to="/assets" search={{ env }}>
                {number(view.fresh)} of {number(view.total)} up to date
              </Link>,
            ],
            [
              'Services',
              <Link key="services" to="/services" search={{ env }}>
                {services.length
                  ? `${number(working)} of ${number(services.length)} working`
                  : 'None are watched'}
              </Link>,
            ],
          ]}
        />
      </Block>
    </>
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
          <Link to="/branches" search={{ env }} className={buttonVariants()}>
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

const shownTeams = 8

function TeamsBehind({ env, view }: { env: Env; view: HomeView }) {
  const behind = view.rows
    .map((row) => ({ ...row, behind: row.stopped + row.late }))
    .filter((row) => row.behind)
    .sort((a, b) => b.behind - a.behind)
  if (!behind.length) return null
  const calm = view.rows.length - behind.length
  const more = behind.length - shownTeams
  return (
    <>
      <ListStrip title="Tables behind, by team">
        {number(view.stopped + view.late)} of {number(view.total)}
      </ListStrip>
      <Lines label="Tables behind, by team" lined>
        {behind.slice(0, shownTeams).map((row) => (
          <Line
            key={row.team}
            aside={`${number(row.behind)} of ${number(row.tables)}`}
          >
            <Link
              to="/assets"
              search={{ env, team: row.team, state: 'attention' }}
              title={row.team}
              className="text-foreground hover:text-link"
            >
              {teamName(row.team)}
            </Link>
          </Line>
        ))}
        {more > 0 ? (
          <Line>
            <Link to="/assets" search={{ env, state: 'attention' }}>
              {counted(more, 'more team')}
            </Link>
          </Line>
        ) : calm ? (
          <Line aside="None">
            The other {calm === 1 ? 'team' : `${number(calm)} teams`}
          </Line>
        ) : null}
      </Lines>
    </>
  )
}

/** What can wait: tables that are late, and those that nobody owns. */
function Later({
  env,
  view,
  unowned,
  teams,
}: {
  env: Env
  view: HomeView
  unowned: number
  teams?: Array<string>
}) {
  if (!unowned && !view.late) return null
  return (
    <>
      <ListStrip title="When you have a minute" />
      <Lines label="When you have a minute" lined>
        {view.late ? (
          <Line
            aside={
              <TableListButton
                env={env}
                title="Tables that are late"
                filter={{ state: 'late', teams }}
              >
                See which
              </TableListButton>
            }
          >
            {counted(view.late, 'table')} {are(view.late)} late
          </Line>
        ) : null}
        {unowned ? (
          <Line
            aside={
              <TableListButton
                env={env}
                title="Tables without an owner"
                filter={{ owned: false }}
              >
                See which
              </TableListButton>
            }
          >
            {counted(unowned, 'table')} {are(unowned, 'has', 'have')} no owner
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
                <Link to="/pipelines" search={{ env }}>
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

function TeamChoice({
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
          ? `Your teams: ${chosen.map(teamName).join(', ')}`
          : 'Choose your teams. This browser remembers them.'
      }
      framed
    >
      <div className="mt-3 flex flex-wrap gap-2">
        {names.map((team) => {
          const on = chosen.includes(team)
          return (
            <Button
              variant="chip"
              key={team}
              aria-pressed={on}
              onClick={() =>
                remember(
                  `phlo:teams:${env}`,
                  on
                    ? chosen.filter((item) => item !== team)
                    : [...chosen, team],
                )
              }
            >
              {teamName(team)}
            </Button>
          )
        })}
      </div>
    </Fold>
  )
}
