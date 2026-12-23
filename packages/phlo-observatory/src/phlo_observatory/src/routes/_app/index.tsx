/** Home: what is wrong right now, what to do about it, and how the rest is. */
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import {
  CircleCheckIcon,
  ClockAlertIcon,
  GitPullRequestIcon,
  PlusIcon,
  ServerOffIcon,
  SquareTerminalIcon,
  UserXIcon,
} from 'lucide-react'
import { getWapRuns } from '@/lib/data/api/branches'
import {
  environmentServices,
  serviceHealthLabel,
  serviceHealthTone,
} from '@/lib/data/api/client'
import { homeRest, homeTitle, homeView } from '@/lib/home'
import { remember, useRemembered } from '@/lib/remembered'
import { ago } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { cn } from '@/lib/utils'
import {
  are,
  counted,
  number,
  sentence,
  tableName,
  teamName,
} from '@/lib/words'
import { FactPanel, PageTitle, Panel } from '@/components/activity/panel'
import {
  ProblemTile,
  ReasonTile,
  reasonStory,
} from '@/components/activity/reason'
import { TableListButton } from '@/components/activity/table-list'
import { servicesDown } from '@/components/phlo/nav-badges'
import { Eyebrow, PageBody, PageHeader } from '@/components/phlo/page'
import { Start } from '@/components/file-tables/start'
import { FixRowLink } from '@/components/file-tables/fix-link'
import { EmptyState, PanelUnavailable } from '@/components/phlo/states'
import { Badge } from '@/components/ui/badge'
import { buttonVariants } from '@/components/ui/button'
import { Segmented } from '@/components/ui/toggle-group'
import type * as React from 'react'
import type { LucideIcon } from 'lucide-react'
import type { HomeView, Problem } from '@/lib/home'
import type { Activity } from '@/lib/data/api/activity'
import type { ObservatoryServiceList } from '@/lib/data/api/client'
import type { Env } from '@/lib/data/types'

type Services = ObservatoryServiceList['items']
type Held = Awaited<ReturnType<typeof getWapRuns>>['items'][number]

export const Route = createFileRoute('/_app/')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  // Everything else on this page is what the menu's numbers are made of too.
  loader: async ({ deps }) => {
    try {
      const held = await getWapRuns({ data: deps })
      return held.items.filter((run) => run.approval?.state === 'awaiting')
    } catch {
      return []
    }
  },
  head: () => ({ meta: [{ title: 'Home · phlo' }] }),
  component: HomePage,
})

const trouble = (service: Services[number]) =>
  service.detail ?? serviceHealthLabel(service)

const parseTeams = (stored: unknown) =>
  Array.isArray(stored)
    ? stored.filter((team): team is string => typeof team === 'string')
    : []

function HomePage() {
  const { env, activity, services, workspaceFeatures } =
    getRouteApi('/_app').useLoaderData()
  const approvals = Route.useLoaderData()
  useRefresh(30)
  if (activity && isNew(activity))
    return <NewProject env={env} activity={activity} services={services} />
  return (
    <>
      <PageHeader
        title="Home"
        meta="Checked just now"
        actions={
          <>
            {workspaceFeatures?.query === false ? null : (
              <Link
                to="/query"
                search={{ env }}
                className={buttonVariants({ variant: 'outline' })}
              >
                <SquareTerminalIcon /> Ask a question
              </Link>
            )}
            <Link to="/sources" search={{ env }} className={buttonVariants()}>
              <PlusIcon /> Add data
            </Link>
          </>
        }
      />
      <PageBody className="lg:px-9 lg:py-8">
        {activity ? (
          <Home
            env={env}
            activity={activity}
            services={services}
            approvals={approvals}
          />
        ) : (
          <PanelUnavailable
            title="Runs"
            message="phlo could not read what has been running, so Home has nothing to show."
          />
        )}
      </PageBody>
    </>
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
      <PageBody className="lg:px-9 lg:py-8">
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

function Home({
  env,
  activity,
  services,
  approvals,
}: {
  env: Env
  activity: Activity
  services: Services | null
  approvals: Array<Held>
}) {
  const saved = useRemembered(`phlo:teams:${env}`, parseTeams)
  const only = useRemembered(`phlo:only-mine:${env}`, (value) => value === true)
  const known = activity.tables.teams.map((row) => row.team)
  const teams = saved.filter((team) => known.includes(team))
  const choosing = only && !teams.length
  const shownTeams = only && teams.length ? teams : undefined
  const view = homeView(activity, shownTeams ?? null)
  const down = services ? servicesDown(services) : []
  return (
    <>
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <PageTitle title={homeTitle(view, down.length)}>
          {homeRest(view)}
          {approvals.length
            ? ` ${counted(approvals.length, 'load')} ${approvals.length === 1 ? 'is' : 'are'} waiting for approval.`
            : ''}
        </PageTitle>
        {known.length > 1 ? (
          <Segmented
            aria-label="Whose tables to show"
            value={only ? 'mine' : 'everyone'}
            onValueChange={(value) =>
              remember(`phlo:only-mine:${env}`, value === 'mine')
            }
            options={[
              { value: 'everyone', label: 'Everyone' },
              { value: 'mine', label: 'My teams' },
            ]}
          />
        ) : null}
      </div>
      {only ? (
        <TeamChoice env={env} known={known} chosen={teams} open={choosing} />
      ) : null}
      <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1fr)_312px] xl:gap-8">
        <div className="flex min-w-0 flex-col gap-6">
          <Attention
            env={env}
            view={view}
            down={down}
            approvals={approvals}
            now={activity.observed_at}
          />
          <Later env={env} activity={activity} view={view} teams={shownTeams} />
        </div>
        <aside
          aria-label="The rest of the lakehouse"
          className="grid gap-3 sm:grid-cols-2 xl:grid-cols-1"
        >
          <TablesPanel env={env} view={view} />
          <RunsPanel env={env} activity={activity} />
          <ServicesPanel env={env} services={services} />
        </aside>
      </div>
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
    <details
      open={open || undefined}
      className="rounded-xl border border-border-card px-4 py-3 text-[13px]"
    >
      <summary className="cursor-pointer text-text-2">
        {chosen.length
          ? `Your teams: ${chosen.map(teamName).join(', ')}`
          : 'Choose your teams. This browser remembers them.'}
      </summary>
      <div className="mt-3 flex flex-wrap gap-2">
        {names.map((team) => {
          const on = chosen.includes(team)
          return (
            <button
              key={team}
              type="button"
              aria-pressed={on}
              onClick={() =>
                remember(
                  `phlo:teams:${env}`,
                  on
                    ? chosen.filter((item) => item !== team)
                    : [...chosen, team],
                )
              }
              className={cn(
                'h-8 cursor-pointer rounded-full border border-border px-3 text-[13px] text-text-2 hover:bg-soft',
                on && 'border-primary bg-primary-soft text-foreground',
              )}
            >
              {teamName(team)}
            </button>
          )
        })}
      </div>
    </details>
  )
}

function Item({
  tile,
  title,
  when,
  children,
  actions,
}: {
  tile: React.ReactNode
  title: string
  when?: string
  children: React.ReactNode
  actions: React.ReactNode
}) {
  return (
    <li className="flex gap-4 border-t border-line p-4 first:border-t-0 lg:p-5">
      {tile}
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex items-baseline gap-3">
          <h3 className="m-0 min-w-0 flex-1 text-sm font-semibold break-words">
            {title}
          </h3>
          {when ? (
            <span className="shrink-0 text-[12.5px] text-muted-foreground">
              {when}
            </span>
          ) : null}
        </div>
        <p className="m-0 max-w-[80ch] text-[13px] leading-normal text-text-2">
          {children}
        </p>
        <div className="mt-2 flex flex-wrap items-center gap-2">{actions}</div>
      </div>
    </li>
  )
}

function ProblemItem({
  env,
  problem: { reason, stopped, jobs },
  now,
  first,
}: {
  env: Env
  problem: Problem
  now: string
  first: boolean
}) {
  const style = buttonVariants({
    variant: first && reason.kind !== 'row' ? 'default' : 'outline',
  })
  return (
    <Item
      tile={<ReasonTile kind={reason.kind} />}
      title={reason.title}
      when={ago(reason.last_failed_at, now)}
      actions={
        <>
          <FixRowLink
            env={env}
            kind={reason.kind}
            asset={reason.affected[0]}
            first={first}
          />
          {stopped + jobs.length > 1 ? (
            <Link
              to="/runs/causes/$causeId"
              params={{ causeId: reason.id }}
              search={{ env }}
              className={style}
            >
              See all {number(stopped + jobs.length)}
            </Link>
          ) : (
            <Link
              to="/runs/$runId"
              params={{ runId: reason.latest_run_id }}
              search={{ env }}
              className={style}
            >
              See what happened
            </Link>
          )}
        </>
      }
    >
      {reasonStory(reason, stopped, jobs)}
    </Item>
  )
}

const allQuiet = (
  <EmptyState title="Nothing needs you">
    phlo tells you here when a load fails, a service goes down, or something
    waits for your approval.
  </EmptyState>
)

function DownItem({ env, down }: { env: Env; down: Services }) {
  const [first, ...others] = down
  if (!first) return null
  return (
    <Item
      tile={<ProblemTile Icon={ServerOffIcon} />}
      title={
        others.length
          ? `${counted(down.length, 'service')} are down`
          : `${first.id} is down`
      }
      actions={
        <Link
          to="/services"
          search={{ env }}
          className={buttonVariants({ variant: 'outline' })}
        >
          See the services
        </Link>
      }
    >
      {others.length
        ? down
            .slice(0, 3)
            .map((service) => `${service.id}: ${trouble(service)}`)
            .join('. ')
        : `${sentence(trouble(first))}.`}
    </Item>
  )
}

const shownProblems = 6

function Attention({
  env,
  view,
  down,
  approvals,
  now,
}: {
  env: Env
  view: HomeView
  down: Services
  approvals: Array<Held>
  now: string
}) {
  const problems = view.problems.slice(0, shownProblems)
  const more = view.problems.length - problems.length
  if (!problems.length && !down.length && !approvals.length) return allQuiet
  return (
    <Panel aria-label="What needs attention">
      <ul className="m-0 list-none p-0">
        {problems.map((problem, index) => (
          <ProblemItem
            key={problem.reason.id}
            env={env}
            problem={problem}
            now={now}
            first={index === 0}
          />
        ))}
        {down.length ? <DownItem env={env} down={down} /> : null}
        {approvals.slice(0, 3).map((run) => (
          <Item
            key={run.logical_run_id}
            tile={<ProblemTile Icon={GitPullRequestIcon} tone="warn" />}
            title="A load is waiting for approval"
            when={ago(run.approval?.requested_at ?? run.created_at, now)}
            actions={
              <Link
                to="/branches"
                search={{ env }}
                className={buttonVariants({ variant: 'outline' })}
              >
                Review it
              </Link>
            }
          >
            {approvalSays(run)} Nothing is published until someone says yes.
          </Item>
        ))}
      </ul>
      {more > 0 ? (
        <div className="border-t border-line px-5 py-3 text-[13px]">
          <Link to="/runs" search={{ env }}>
            {counted(more, 'more problem')}
          </Link>
        </div>
      ) : null}
    </Panel>
  )
}

function approvalSays(run: Held) {
  const tables = (run.approval?.required_by ?? [])
    .filter((item) => item.startsWith('asset:'))
    .map((item) => tableName(item.slice('asset:'.length)))
  return tables.length
    ? `New data for ${tables.slice(0, 3).join(', ')} is ready and checked.`
    : 'New data is ready and checked.'
}

function LaterItem({
  Icon,
  title,
  children,
  action,
}: {
  Icon: LucideIcon
  title: string
  children: React.ReactNode
  action: React.ReactNode
}) {
  return (
    <li className="flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line px-1 py-3.5 text-[13px] first:border-t-0">
      <Icon className="size-4 text-muted-foreground" aria-hidden />
      <span>{title}</span>
      <span className="text-[12.5px] text-muted-foreground">{children}</span>
      <span className="ml-auto">{action}</span>
    </li>
  )
}

function Later({
  env,
  activity,
  view,
  teams,
}: {
  env: Env
  activity: Activity
  view: HomeView
  teams?: Array<string>
}) {
  const unowned = teams ? 0 : activity.tables.without_owner
  if (!unowned && !view.late) return null
  return (
    <section aria-labelledby="later-heading" className="flex flex-col gap-2">
      <Eyebrow>
        <h2 id="later-heading" className="m-0 text-[inherit] font-normal">
          When you have a minute
        </h2>
      </Eyebrow>
      <Panel className="px-4">
        <ul className="m-0 list-none p-0">
          {view.late ? (
            <LaterItem
              Icon={ClockAlertIcon}
              title={`${counted(view.late, 'table')} ${view.late === 1 ? 'is' : 'are'} late`}
              action={
                <TableListButton
                  env={env}
                  title="Tables that are late"
                  filter={{ state: 'late', teams }}
                >
                  See which
                </TableListButton>
              }
            >
              Older than they are meant to be
            </LaterItem>
          ) : null}
          {unowned ? (
            <LaterItem
              Icon={UserXIcon}
              title={`${counted(unowned, 'table')} ${unowned === 1 ? 'has' : 'have'} no owner`}
              action={
                <TableListButton
                  env={env}
                  title="Tables without an owner"
                  filter={{ owned: false }}
                >
                  See which
                </TableListButton>
              }
            >
              Set owner= on {unowned === 1 ? 'it' : 'them'} so people know who
              to ask
            </LaterItem>
          ) : null}
        </ul>
      </Panel>
    </section>
  )
}

function TablesPanel({ env, view }: { env: Env; view: HomeView }) {
  const rows = view.rows.filter((row) => row.stopped + row.late > 0).slice(0, 5)
  const calm = view.rows.length - rows.length
  return (
    <FactPanel
      label="Tables"
      to="/assets"
      env={env}
      fact={`${number(view.fresh)} of ${number(view.total)} up to date`}
    >
      {rows.map((row) => {
        const share = (count: number) => `${(100 * count) / row.tables}%`
        return (
          <div
            key={row.team}
            className="grid grid-cols-[84px_minmax(0,1fr)_28px] items-center gap-2 text-[12.5px]"
          >
            <Link
              to="/assets"
              search={{ env, team: row.team, state: 'attention' }}
              title={row.team}
              className="truncate text-foreground hover:text-link"
            >
              {teamName(row.team)}
            </Link>
            <span
              aria-hidden
              className="flex h-[5px] overflow-hidden rounded-full bg-ok-bar"
            >
              <span
                className="ml-auto bg-warn-bar"
                style={{ width: share(row.late) }}
              />
              <span className="bg-bad" style={{ width: share(row.stopped) }} />
            </span>
            <span className="text-right">
              {number(row.stopped + row.late)}
              <span className="sr-only"> of {row.tables} stopped or late</span>
            </span>
          </div>
        )
      })}
      {rows.length && calm ? (
        <p className="m-0 text-[12.5px] text-muted-foreground">
          {counted(calm, 'other team')} {calm === 1 ? 'has' : 'have'} none
          waiting
        </p>
      ) : null}
    </FactPanel>
  )
}

function RunsPanel({ env, activity }: { env: Env; activity: Activity }) {
  const { worked, failed, running, waiting } = activity.runs
  const now = [
    running ? `${number(running)} running now` : '',
    waiting ? `${number(waiting)} waiting` : '',
  ].filter(Boolean)
  return (
    <FactPanel
      label="Runs in the last 24 hours"
      to="/runs"
      env={env}
      fact={
        worked + failed
          ? `${number(worked)} worked, ${number(failed)} failed`
          : 'None finished'
      }
    >
      <p className="m-0 text-[12.5px] text-muted-foreground">
        {failed ? `${counted(activity.reasons.length, 'cause')}. ` : ''}
        {now.length ? now.join(', ') : 'Nothing is running'}
      </p>
    </FactPanel>
  )
}

function ServicesPanel({
  env,
  services,
}: {
  env: Env
  services: Services | null
}) {
  if (!services)
    return (
      <FactPanel
        label="Services"
        to="/services"
        env={env}
        fact="Could not be checked"
      />
    )
  const watched = environmentServices(services)
  const down = servicesDown(services)
  const up = watched.filter((service) => serviceHealthTone(service) === 'ok')
  return (
    <FactPanel
      label="Services"
      to="/services"
      env={env}
      fact={
        watched.length
          ? `${up.length} of ${watched.length} running`
          : 'None are watched'
      }
    >
      {down.length ? (
        <p className="m-0 text-[12.5px] text-bad-text">
          {down.map((service) => service.id).join(', ')}{' '}
          {down.length === 1 ? 'is' : 'are'} down
        </p>
      ) : watched.length && up.length === watched.length ? (
        <p className="m-0 flex items-center gap-1.5 text-[12.5px] text-muted-foreground">
          <CircleCheckIcon className="size-3.5 text-ok-text" /> All answering
        </p>
      ) : null}
    </FactPanel>
  )
}
