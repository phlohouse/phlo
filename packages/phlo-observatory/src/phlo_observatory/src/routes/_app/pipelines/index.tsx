/** Pipeline catalogue composed from environment-scoped API observations. */
import * as React from 'react'
import {
  Link,
  createFileRoute,
  getRouteApi,
  useRouter,
} from '@tanstack/react-router'
import {
  ChevronRightIcon,
  SearchIcon,
  SlidersHorizontalIcon,
} from 'lucide-react'
import { CompactPipelines } from '@/components/pipelines/compact'
import { getPipelineList } from '@/lib/data/api/pipelines'
import { PageHeader } from '@/components/phlo/page'
import {
  Facet,
  HealthMix,
  ViewSwitch,
  pipelineSearchSchema,
  runColor,
} from '@/components/pipelines/bits'
import { Checkbox } from '@/components/ui/checkbox'
import { Button } from '@/components/ui/button'
import { Segmented } from '@/components/ui/toggle-group'
import { cn, formatJobLabel } from '@/lib/utils'
import { Dot } from '@/components/phlo/status'
import {
  observedRunState,
  ownsJob,
  pipelineGroupName,
  pipelineMatches,
} from '@/components/pipelines/evidence'
import { DataTable } from '@/components/ui/table'
import type { Column } from '@/components/ui/table'
import type { ApiRun } from '@/lib/data/api/pipelines'

export { observedRunState } from '@/components/pipelines/evidence'

export const Route = createFileRoute('/_app/pipelines/')({
  validateSearch: pipelineSearchSchema,
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps }) => getPipelineList({ data: deps.env }),
  head: () => ({ meta: [{ title: 'Jobs and schedules · phlo' }] }),
  component: PipelinesPage,
})

type Job = Awaited<ReturnType<typeof getPipelineList>>['jobs'][number]
type ObservedJob = Job & {
  runs: Array<ApiRun>
  latest?: ApiRun
  failing: boolean
}

const runStates = {
  failed: { label: 'Failed', tone: 'bad' },
  succeeded: { label: 'Succeeded', tone: 'ok' },
  other: { label: 'Other run states', tone: 'info' },
  unknown: { label: 'No run observed', tone: 'neutral' },
} as const

function PipelinesPage() {
  const { jobs, runs, env } = Route.useLoaderData()
  const search = Route.useSearch()
  const { q, by, owners, sources, states, saved } = search
  const { me } = getRouteApi('/_app').useLoaderData()
  const navigate = Route.useNavigate()
  const router = useRouter()
  const [open, setOpen] = React.useState<Set<string>>(() => new Set())
  const [layout, setLayout] = React.useState(() =>
    jobs.length <= 12 ? 'compact' : 'grouped',
  )
  const [filtersOpen, setFiltersOpen] = React.useState(false)
  const observed = React.useMemo<Array<ObservedJob>>(
    () =>
      jobs.map((job) => {
        const history = runs
          .filter((run) => run.job_id === job.id)
          .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
          .slice(0, 24)
        return {
          ...job,
          runs: history,
          latest: history[0],
          failing: history[0]?.status === 'FAILURE',
        }
      }),
    [jobs, runs],
  )
  const mine = (job: Job) => ownsJob(job, me)
  const groupName = (job: Job) => pipelineGroupName(job, by)
  const visible = observed.filter((job) =>
    pipelineMatches(job, job.latest, search, me),
  )
  const attention = visible.filter((job) => job.failing)
  const grouped = [
    ...new Set(visible.filter((job) => !job.failing).map(groupName)),
  ].map((name) => ({
    name,
    jobs: visible.filter((job) => !job.failing && groupName(job) === name),
  }))
  const success = runs.filter((run) => run.status === 'SUCCESS').length
  const failed = runs.filter((run) => run.status === 'FAILURE').length
  const unknown =
    jobs.length -
    observed.filter((job) => job.latest?.status === 'SUCCESS' || job.failing)
      .length
  const setQuery = (value: string) =>
    void navigate({
      search: (previous) => ({ ...previous, q: value }),
      replace: true,
    })
  const toggleGroup = (name: string) =>
    setOpen((current) => {
      const next = new Set(current)
      next.has(name) ? next.delete(name) : next.add(name)
      return next
    })
  const facets = (
    <>
      <Facet title="Status">
        {(Object.keys(runStates) as Array<keyof typeof runStates>).map(
          (state) => (
            <FacetItem
              key={state}
              checked={states.includes(state)}
              onChange={(checked) =>
                void navigate({
                  search: (previous) => ({
                    ...previous,
                    states: checked
                      ? [...states, state]
                      : states.filter((value) => value !== state),
                  }),
                  replace: true,
                })
              }
              count={
                observed.filter((job) => observedRunState(job.latest) === state)
                  .length
              }
            >
              <Dot tone={runStates[state].tone} />
              {runStates[state].label}
            </FacetItem>
          ),
        )}
      </Facet>
      <Facet title="Source">
        {[...new Set(jobs.map((job) => job.source ?? ''))]
          .sort()
          .map((source) => (
            <FacetItem
              key={source}
              checked={sources.includes(source)}
              count={jobs.filter((job) => (job.source ?? '') === source).length}
              onChange={(on) =>
                void navigate({
                  search: (previous) => ({
                    ...previous,
                    sources: on
                      ? [...sources, source]
                      : sources.filter((value) => value !== source),
                  }),
                  replace: true,
                })
              }
            >
              {source || 'Unknown source'}
            </FacetItem>
          ))}
      </Facet>
      <Facet title="Owner">
        {[
          ...new Set(
            jobs.flatMap((job) => (job.owners.length ? job.owners : [''])),
          ),
        ]
          .sort()
          .map((owner) => (
            <FacetItem
              key={owner}
              checked={owners.includes(owner)}
              count={
                jobs.filter((job) =>
                  owner ? job.owners.includes(owner) : !job.owners.length,
                ).length
              }
              onChange={(on) =>
                void navigate({
                  search: (previous) => ({
                    ...previous,
                    owners: on
                      ? [...owners, owner]
                      : owners.filter((value) => value !== owner),
                  }),
                  replace: true,
                })
              }
            >
              {owner || 'Unknown owner'}
            </FacetItem>
          ))}
      </Facet>
      <Facet title="Saved views">
        {(['mine', 'release'] as const).map((view) => (
          <FacetItem
            key={view}
            checked={saved.includes(view)}
            count={
              jobs.filter((job) =>
                view === 'mine' ? mine(job) : job.feeds_batch_release,
              ).length
            }
            onChange={(on) =>
              void navigate({
                search: (previous) => ({
                  ...previous,
                  saved: on
                    ? [...saved, view]
                    : saved.filter((value) => value !== view),
                }),
                replace: true,
              })
            }
          >
            {view === 'mine' ? 'My jobs' : 'Feeds batch release'}
          </FacetItem>
        ))}
      </Facet>
      <button
        type="button"
        className="min-h-10 self-start px-1.5 text-sm text-link"
        onClick={() =>
          void navigate({
            search: {
              env,
              q: '',
              by,
              owners: [],
              sources: [],
              saved: [],
              states: ['failed', 'succeeded', 'other', 'unknown'],
            },
            replace: true,
          })
        }
      >
        Clear filters
      </button>
    </>
  )
  const searchBox = (id: string, className?: string) => (
    <label
      htmlFor={id}
      className={cn(
        'flex h-8 items-center gap-2 rounded-lg border border-border bg-raised px-2.5 text-muted-foreground focus-within:border-primary',
        className,
      )}
    >
      <SearchIcon className="size-3.5" />
      <span className="sr-only">Find a job</span>
      <input
        id={id}
        type="search"
        value={q}
        onChange={(event) => setQuery(event.target.value)}
        placeholder="Find a job"
        className="min-w-0 flex-1 border-0 bg-transparent text-[13.5px] text-foreground outline-none placeholder:text-faint"
      />
    </label>
  )
  return (
    <>
      <PageHeader
        title="Jobs and schedules"
        meta={`${jobs.length} jobs · ${runs.length} observed runs · ${env}`}
        actions={
          <>
            <Button
              variant="outline"
              render={<Link to="/reports" search={{ env, attempt: 1 }} />}
            >
              Durable reports
            </Button>
            <Button variant="outline" onClick={() => void router.invalidate()}>
              Refresh
            </Button>
            <ViewSwitch current="list" env={env} />
          </>
        }
      />
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2.5 border-b border-line bg-card/60 px-4 py-2 lg:px-6">
        <div className="flex flex-wrap items-center gap-2.5">
          {searchBox('job-search', 'w-[220px] sm:w-[260px]')}
          <Segmented
            aria-label="Pipeline layout"
            value={layout}
            onValueChange={setLayout}
            options={[
              { value: 'compact', label: 'Compact' },
              { value: 'grouped', label: 'Grouped' },
            ]}
          />
        </div>
        {layout === 'grouped' ? (
          <div className="flex items-center gap-2">
            <span className="text-[13px] text-muted-foreground">Group by</span>
            <Segmented
              aria-label="Group jobs by"
              value={by}
              options={[
                { value: 'domain', label: 'Domain' },
                { value: 'owner', label: 'Owner' },
                { value: 'source', label: 'Source' },
              ]}
              onValueChange={(value) => {
                setOpen(new Set())
                void navigate({
                  search: (previous) => ({ ...previous, by: value }),
                  replace: true,
                })
              }}
            />
          </div>
        ) : null}
      </div>
      {layout === 'compact' ? (
        <CompactPipelines jobs={visible} runs={runs} env={env} />
      ) : (
        <>
          <div className="hidden shrink-0 items-center gap-4 border-b border-line px-5 py-3 md:flex">
            <HealthMix
              className="h-2.5 flex-1 gap-0.5"
              label={`${failed} failing runs, ${success} succeeded runs, ${runs.length - success - failed} other runs`}
              parts={[
                { n: failed, cls: 'bg-bad' },
                { n: success, cls: 'bg-sla-ok' },
                { n: runs.length - success - failed, cls: 'bg-skip-line' },
              ]}
            />
            <Legend cls="bg-bad">{failed} failed runs</Legend>
            <Legend cls="bg-sla-ok">{success} succeeded runs</Legend>
            <Legend cls="bg-skip-line">{unknown} jobs unknown</Legend>
          </div>
          <div className="flex shrink-0 flex-col gap-3 border-b border-line px-4 py-3 lg:hidden">
            <div className="flex gap-2">
              {searchBox('job-search-mobile', 'h-10 flex-1')}
              <button
                type="button"
                aria-expanded={filtersOpen}
                onClick={() => setFiltersOpen((v) => !v)}
                className="flex h-10 items-center gap-2 rounded-lg border border-border px-3 text-[13.5px]"
              >
                <SlidersHorizontalIcon className="size-3.5" /> Filters
              </button>
            </div>
            {filtersOpen ? (
              <div className="grid gap-4 sm:grid-cols-2">{facets}</div>
            ) : null}
          </div>
          <div className="flex min-h-0 flex-1">
            <aside
              aria-label="Filters"
              className="hidden w-[216px] shrink-0 flex-col gap-[18px] overflow-y-auto border-r border-line px-2.5 py-3.5 lg:flex"
            >
              {facets}
            </aside>
            <section
              aria-label="Jobs"
              className="min-h-0 min-w-0 flex-1 overflow-y-auto p-4 lg:p-5"
            >
              <DataTable
                label="Jobs"
                stacks
                rowKey={(job) => job.id}
                columns={jobColumns(env)}
                groups={[
                  ...(attention.length
                    ? [
                        {
                          key: 'attention',
                          title: `Need attention · ${attention.length}`,
                          rows: attention,
                        },
                      ]
                    : []),
                  ...grouped.map((group) => ({
                    key: `group:${group.name}`,
                    title: (
                      <GroupToggle
                        name={group.name}
                        jobs={group.jobs}
                        expanded={open.has(group.name)}
                        onToggle={() => toggleGroup(group.name)}
                      />
                    ),
                    rows: open.has(group.name) ? group.jobs : [],
                  })),
                ]}
                empty="No jobs match these filters."
                footer={`Showing ${visible.length} of ${jobs.length} · ${runs.length} environment-scoped runs`}
              />
            </section>
          </div>
        </>
      )}
    </>
  )
}

type PipelineEnv = Awaited<ReturnType<typeof getPipelineList>>['env']

const jobColumns = (env: PipelineEnv): Array<Column<ObservedJob>> => [
  {
    key: 'job',
    head: 'Job',
    kind: 'code',
    title: (job) => job.id,
    className: 'max-lg:flex-1',
    cell: (job) => (
      <span className="flex min-w-0 items-center gap-2.5">
        <Dot tone={runStates[observedRunState(job.latest)].tone} />
        <Link
          to="/pipelines/$jobName"
          params={{ jobName: job.id }}
          search={(previous) => ({ ...previous, env, run: undefined })}
          className="min-w-0 truncate text-foreground"
        >
          {formatJobLabel(job.id)}
        </Link>
      </span>
    ),
  },
  {
    key: 'domain',
    head: 'Domain',
    width: '120px',
    className: 'text-muted-foreground',
    cell: (job) => job.domain ?? 'Unknown domain',
  },
  {
    key: 'state',
    head: 'Last result',
    width: '130px',
    className: (job) =>
      job.failing ? 'text-bad-text' : 'text-muted-foreground',
    cell: (job) => runStates[observedRunState(job.latest)].label,
  },
  {
    key: 'runs',
    head: 'Last 24 observed',
    width: '266px',
    phone: 'line',
    cell: (job) => <RunCells job={job} env={env} />,
  },
  {
    key: 'last',
    head: 'Last run',
    width: '104px',
    kind: 'number',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: (job) => job.latest?.created_at,
    cell: (job) =>
      job.latest
        ? `${new Date(job.latest.created_at).toLocaleTimeString('en-GB', {
            hour: '2-digit',
            minute: '2-digit',
            timeZone: 'UTC',
          })} UTC`
        : 'Unknown',
  },
  {
    key: 'owner',
    head: 'Owner',
    width: '130px',
    phone: 'hide',
    className: 'text-muted-foreground',
    title: (job) => job.owners.join(' · '),
    cell: (job) => job.owners.join(' · ') || 'Unknown owner',
  },
]

function GroupToggle({
  name,
  jobs,
  expanded,
  onToggle,
}: {
  name: string
  jobs: Array<ObservedJob>
  expanded: boolean
  onToggle: () => void
}) {
  return (
    <button
      type="button"
      aria-expanded={expanded}
      onClick={onToggle}
      className="flex w-full cursor-pointer items-center gap-2.5 text-left"
    >
      <ChevronRightIcon
        aria-hidden
        className={cn(
          'size-3 shrink-0 text-faint transition-transform',
          expanded && 'rotate-90',
        )}
      />
      <span className="truncate text-[13px] text-foreground">{name}</span>
      <span>{jobs.length} jobs</span>
      <span className="ml-auto">
        <GroupRuns jobs={jobs} />
      </span>
    </button>
  )
}

function RunCells({
  job,
  env,
}: {
  job: ObservedJob
  env: Awaited<ReturnType<typeof getPipelineList>>['env']
}) {
  return (
    <span className="flex gap-0.5">
      {job.runs.toReversed().map((run) => (
        <Link
          key={run.run_id}
          to="/pipelines/$jobName"
          params={{ jobName: job.id }}
          search={(previous) => ({ ...previous, env, run: run.run_id })}
          title={`${run.status} · ${run.created_at}`}
          className={cn('h-[22px] w-2 rounded-[2px]', runColor(run.status))}
        />
      ))}
      {!job.runs.length ? (
        <span className="text-xs text-muted-foreground">Not observed</span>
      ) : null}
    </span>
  )
}
function GroupRuns({ jobs }: { jobs: Array<ObservedJob> }) {
  const latest = jobs.flatMap((j) => j.runs.slice(0, 4)).slice(0, 16)
  return (
    <span className="flex gap-0.5">
      {latest.map((run) => (
        <span
          key={run.run_id}
          className={cn('h-2 w-2 rounded-[2px]', runColor(run.status))}
        />
      ))}
    </span>
  )
}
function FacetItem({
  checked,
  onChange,
  count,
  children,
}: {
  checked: boolean
  onChange: (value: boolean) => void
  count: number
  children: React.ReactNode
}) {
  const id = React.useId()
  return (
    <div className="flex h-7 items-center gap-2 rounded-md px-1.5 text-[13px] text-text-2 hover:bg-soft">
      <Checkbox
        id={id}
        aria-labelledby={`${id}-label`}
        checked={checked}
        onCheckedChange={(value) => onChange(value === true)}
        className="size-3.5"
      />
      <label
        id={`${id}-label`}
        htmlFor={id}
        className="flex flex-1 items-center gap-2"
      >
        {children}
        <span
          aria-hidden
          className="ml-auto font-mono text-[11.5px] text-muted-foreground"
        >
          {count}
        </span>
      </label>
    </div>
  )
}
function Legend({ cls, children }: { cls: string; children: React.ReactNode }) {
  return (
    <span className="flex items-center gap-1.5 text-[13px] whitespace-nowrap">
      <span className={cn('size-2 rounded-[2px]', cls)} />
      {children}
    </span>
  )
}
