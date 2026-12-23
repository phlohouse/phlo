/** All runs: why some failed, each reason once, then who ran what and when. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { PlayIcon, XIcon } from 'lucide-react'
import { z } from 'zod'
import {
  getRunsPage,
  rangeSchema,
  runStateSchema,
} from '@/lib/data/api/activity'
import { clock, day, moment, span, useTimeZone } from '@/lib/time'
import { rangeOptions, rangeWords } from '@/lib/range'
import { useRefresh } from '@/lib/use-refresh'
import { counted, number, tableName, teamName } from '@/lib/words'
import { FactPanel, PageTitle, Panel } from '@/components/activity/panel'
import { isRetrying, isStanding, standingCount } from '@/lib/reasons'
import { ReasonTile, reasonStory } from '@/components/activity/reason'
import { RunList, runName, stateLabel } from '@/components/activity/run-list'
import { SearchBox } from '@/components/activity/search-box'
import { GridLegend, TeamGrid } from '@/components/activity/team-grid'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { Select } from '@/components/ui/select'
import { Segmented } from '@/components/ui/toggle-group'
import type {
  Activity,
  ActivityRange,
  FailureReason,
  Upcoming,
} from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

const searchSchema = z.object({
  range: rangeSchema.catch('24h').default('24h'),
  state: runStateSchema.optional().catch(undefined),
  team: z.string().optional(),
  q: z.string().optional(),
  start: z.string().optional(),
  end: z.string().optional(),
})

export const Route = createFileRoute('/_app/runs/')({
  validateSearch: searchSchema,
  loaderDeps: ({ search }) => search,
  loader: ({ deps }) => getRunsPage({ data: deps }),
  head: () => ({ meta: [{ title: 'Runs · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: RunsPage,
})

function title({ runs, reasons }: Activity, range: ActivityRange) {
  const when = rangeWords[range]
  if (runs.failed)
    return `${counted(runs.failed, 'run')} failed ${when}, for ${counted(reasons.length, 'reason')}`
  return runs.worked ? `No runs failed ${when}` : `Nothing ran ${when}`
}

function RunsPage() {
  const { activity, runs, upcoming } = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  useRefresh(30)
  const { env, range } = search
  const set = (next: Partial<z.infer<typeof searchSchema>>) =>
    void navigate({
      search: (previous) => ({ ...previous, ...next }),
      replace: true,
      resetScroll: false,
    })
  const none = !activity.runs.worked && !activity.runs.failed
  const busy = activity.runs.running + activity.runs.waiting
  return (
    <>
      <PageHeader
        title="All runs"
        actions={
          <>
            <Segmented
              aria-label="How far back to look"
              value={range}
              onValueChange={(value) =>
                set({ range: value, start: undefined, end: undefined })
              }
              options={rangeOptions}
            />
            <Link to="/pipelines" search={{ env }} className={buttonVariants()}>
              <PlayIcon /> Run something
            </Link>
          </>
        }
      />
      <PageBody className="lg:px-8 lg:py-7">
        <PageTitle title={title(activity, range)}>
          {activity.runs.failed
            ? `${number(activity.runs.worked)} worked. Fix a reason once, then run everything it stopped again together.`
            : none
              ? 'Runs show up here as soon as something starts one.'
              : `${number(activity.runs.worked)} worked.`}
          {activity.complete
            ? ''
            : ' There were more runs than phlo keeps at hand, so the oldest are left out.'}
        </PageTitle>
        {activity.reasons.length ? (
          <Reasons env={env} range={range} activity={activity} zone={zone} />
        ) : null}
        {none && !busy ? (
          <EmptyState title="Nothing has run here yet">
            Start a job, or open a table and choose Run.
          </EmptyState>
        ) : (
          <>
            {activity.teams.length ? (
              <Panel className="flex flex-col gap-3.5 p-4 lg:p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="m-0 text-sm font-medium">
                    Every run, by team and {range === '24h' ? 'hour' : 'day'}
                  </h3>
                  <GridLegend />
                </div>
                <TeamGrid
                  activity={activity}
                  zone={zone}
                  picked={search}
                  onPick={(pick) =>
                    set(
                      pick.team === search.team && pick.start === search.start
                        ? { team: undefined, start: undefined, end: undefined }
                        : { start: undefined, end: undefined, ...pick },
                    )
                  }
                />
              </Panel>
            ) : null}
            <Now
              env={env}
              activity={activity}
              upcoming={upcoming}
              zone={zone}
            />
            <Panel aria-labelledby="runs-heading">
              <div className="flex flex-wrap items-center gap-2.5 p-4">
                <h3
                  id="runs-heading"
                  className="m-0 mr-auto text-sm font-medium"
                >
                  Runs
                </h3>
                {search.start ? (
                  <Button
                    variant="secondary"
                    onClick={() => set({ start: undefined, end: undefined })}
                  >
                    {day(search.start, zone)}, {clock(search.start, zone)}
                    {search.end ? ` to ${clock(search.end, zone)}` : ''}
                    <XIcon aria-label="Show every time" />
                  </Button>
                ) : null}
                <SearchBox
                  key={range}
                  value={search.q ?? ''}
                  onChange={(q) => set({ q: q || undefined })}
                />
                <Select
                  aria-label="Team"
                  className="w-[150px]"
                  value={search.team ?? ''}
                  onValueChange={(team) => set({ team: team || undefined })}
                  options={[
                    { value: '', label: 'All teams' },
                    ...activity.teams
                      .map(({ team }) => ({
                        value: team,
                        label: teamName(team),
                      }))
                      .sort((a, b) => a.label.localeCompare(b.label)),
                  ]}
                />
                <Select
                  aria-label="Result"
                  className="w-[130px]"
                  value={search.state ?? ''}
                  onValueChange={(state) => set({ state: state || undefined })}
                  options={[
                    { value: '', label: 'Any result' },
                    ...runStateSchema.options.map((state) => ({
                      value: state,
                      label: stateLabel[state],
                    })),
                  ]}
                />
              </div>
              <RunList
                key={JSON.stringify(search)}
                first={runs}
                query={search}
                zone={zone}
              />
            </Panel>
          </>
        )}
      </PageBody>
    </>
  )
}

const shownReasons = 8

function Reasons({
  env,
  range,
  activity,
  zone,
}: {
  env: Env
  range: ActivityRange
  activity: Activity
  zone: string
}) {
  const [all, setAll] = React.useState(false)
  const reasons = all
    ? activity.reasons
    : activity.reasons.slice(0, shownReasons)
  return (
    <Panel aria-label="Why runs failed" className="px-4 lg:px-5">
      <ul className="m-0 list-none p-0">
        {reasons.map((reason, index) => (
          <ReasonRow
            key={reason.id}
            env={env}
            range={range}
            reason={reason}
            zone={zone}
            now={activity.observed_at}
            first={index === 0 && isStanding(reason)}
          />
        ))}
      </ul>
      {activity.reasons.length > shownReasons ? (
        <button
          type="button"
          onClick={() => setAll((before) => !before)}
          className="cursor-pointer border-0 py-3 text-[13px] text-link"
        >
          {all
            ? 'Show fewer'
            : `Show ${counted(activity.reasons.length - shownReasons, 'more reason')}`}
        </button>
      ) : null}
    </Panel>
  )
}

function whereItFailed(reason: FailureReason) {
  if (!reason.stopped_count) return reasonStory(reason)
  const [only, ...others] = reason.teams
  if (reason.affected.length === 1 && only?.count === 1)
    return `Only ${tableName(reason.affected[0] ?? '')} is affected.`
  if (only && !others.length) return `All in ${teamName(only.team)}.`
  const shown = reason.teams.slice(0, 4)
  const rest = reason.teams.length - shown.length
  return `${shown.map((row) => `${teamName(row.team)} ${row.count}`).join(', ')}${rest ? ` and ${counted(rest, 'more team')}` : ''}.`
}

function ReasonRow({
  env,
  range,
  reason,
  zone,
  now,
  first,
}: {
  env: Env
  range: ActivityRange
  reason: FailureReason
  zone: string
  now: string
  first: boolean
}) {
  const fixed = !isStanding(reason)
  const stopped = standingCount(reason)
  const since = moment(reason.first_failed_at, zone, now)
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line py-3.5 first:border-t-0">
      <ReasonTile kind={reason.kind} fixed={fixed} />
      <div className="min-w-0 flex-1 basis-[220px]">
        <div className="text-sm font-medium break-words">{reason.title}</div>
        <div className="text-[12.5px] text-muted-foreground">
          {fixed
            ? `Working again since. It first failed at ${since}.`
            : isRetrying(reason)
              ? reasonStory(reason)
              : `${reason.run_count > 1 ? 'Since' : 'At'} ${since}. ${whereItFailed(reason)}`}
        </div>
      </div>
      <span className="text-[13px] tabular-nums">
        {counted(reason.run_count, 'run')}
      </span>
      <Link
        to="/runs/causes/$causeId"
        params={{ causeId: reason.id }}
        search={{ env, range }}
        aria-label={`Open: ${reason.title}`}
        className={buttonVariants({
          variant: first ? 'default' : 'outline',
          className: 'min-w-[88px]',
        })}
      >
        {first && stopped > 1 ? `See all ${number(stopped)}` : 'Open'}
      </Link>
    </li>
  )
}

function Now({
  env,
  activity,
  upcoming,
  zone,
}: {
  env: Env
  activity: Activity
  upcoming: Upcoming | null
  zone: string
}) {
  const { running, waiting } = activity.runs
  const slow = activity.running.filter((run) => run.slow)
  const slowest = slow[0]
  const oldest = activity.running.at(0)
  return (
    <div className="grid gap-4 md:grid-cols-3">
      <FactPanel
        label="Running now"
        env={env}
        fact={
          running || waiting
            ? `${number(running)}${waiting ? `, with ${number(waiting)} waiting` : ''}`
            : 'Nothing'
        }
      >
        {oldest ? (
          <p className="m-0 truncate text-[12.5px] text-muted-foreground">
            <Link
              to="/runs/$runId"
              params={{ runId: oldest.run_id }}
              search={{ env }}
            >
              {runName({ ...oldest, job_id: 'A job' })}
            </Link>
            {oldest.doing ? `: ${oldest.doing}` : ''},{' '}
            {span(oldest.elapsed_seconds)} so far
          </p>
        ) : null}
      </FactPanel>
      <FactPanel
        label="Slower than usual"
        env={env}
        fact={
          slowest
            ? `${runName({ ...slowest, job_id: 'A job' })}, ${span(slowest.elapsed_seconds)}`
            : 'Nothing'
        }
      >
        {slowest?.usual_seconds != null ? (
          <p className="m-0 text-[12.5px] text-muted-foreground">
            It usually takes {span(slowest.usual_seconds)}
            {slow.length > 1 ? `. ${counted(slow.length - 1, 'more')}` : ''}
          </p>
        ) : null}
      </FactPanel>
      <ComingUp env={env} upcoming={upcoming} zone={zone} />
    </div>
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
  return (
    <FactPanel
      label="Coming up"
      to="/pipelines"
      env={env}
      fact={
        !upcoming
          ? 'Schedules could not be read'
          : upcoming.count
            ? `${counted(upcoming.count, 'load')} by ${clock(upcoming.until, zone)}`
            : 'Nothing in the next hour'
      }
    >
      {upcoming?.next_at ? (
        <p className="m-0 truncate text-[12.5px] text-muted-foreground">
          Next at {clock(upcoming.next_at, zone)}:{' '}
          {upcoming.next.map(tableName).join(', ')}
        </p>
      ) : upcoming?.paused ? (
        <p className="m-0 text-[12.5px] text-muted-foreground">
          {counted(upcoming.paused, 'schedule')} switched off
        </p>
      ) : null}
    </FactPanel>
  )
}
