/** One change to the lakehouse itself, from its first step to its last, on a page of its own. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, Missing, PageSkeleton } from '@/components/phlo/states'
import { Said } from '@/components/ui/notice'
import { WhatsNewBlock } from '@/components/host/whats-new'
import { buttonVariants } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { ProgressBar } from '@/components/ui/marks'
import {
  Block,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
  Split,
} from '@/components/ui/split'
import { WorkAgain } from '@/components/work/again'
import { useJob } from '@/components/work/details'
import { JobLog, JobSaid, JobServices } from '@/components/work/job-parts'
import { StepList, StepMark } from '@/components/work/steps'
import { StopWork } from '@/components/work/stop'
import { getHostJobPage, getHostJobs, isOver } from '@/lib/data/api/host'
import { getUpgrades } from '@/lib/data/api/upgrades'
import { moment, useTimeZone } from '@/lib/time'
import { useNow } from '@/lib/use-now'
import { useRead } from '@/lib/use-read'
import { counted, sentence } from '@/lib/words'
import {
  atStep,
  fetchedWords,
  jobAbout,
  jobState,
  jobWords,
  opensItsPage,
  took,
  whoAsked,
} from '@/lib/work'
import type { HostJob, HostJobWithLines } from '@/lib/data/api/host'
import type { Fact } from '@/components/ui/facts'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/work/$jobId')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ params, deps: { env } }) => ({
    job: await getHostJobPage({ data: { env, id: params.jobId } }),
    now: new Date().toISOString(),
  }),
  // It is read again by itself, and what it does can take the API away.
  staleTime: Infinity,
  head: ({ loaderData }) => ({
    meta: [
      {
        title: `${loaderData?.job ? jobWords(loaderData.job).doing : 'A change'} · phlo`,
      },
    ],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: () => (
    <Missing
      title="There is no such change"
      action={<Link to="/services">See the services</Link>}
    >
      phlo keeps the last few hundred things that its computer did.
    </Missing>
  ),
  component: WorkPage,
})

const places: Array<[start: string, label: string, to: string]> = [
  ['services.', 'Services', '/services'],
  ['tools.', 'Tools', '/tools'],
  ['backups.', 'Backups', '/backups'],
  ['upgrades.', 'Upgrades', '/upgrades'],
  ['moves.', 'Upgrades', '/upgrades'],
  ['storage.', 'Storage', '/storage'],
  ['secrets.', 'Passwords', '/passwords'],
  ['settings.', 'Settings', '/settings'],
]
const placeOf = ({ kind }: HostJob) => {
  const found = places.find(([start]) => kind.startsWith(start))
  return found ? { label: found[1], to: found[2] } : { label: 'Home', to: '/' }
}

const stands = {
  worked: 'Done',
  failed: 'Did not work',
  stopped: 'Stopped',
  running: 'Going on now',
  coming: 'Waiting',
  not_reached: 'Not reached',
}

function WorkPage() {
  const { env } = Route.useSearch()
  const { jobId } = Route.useParams()
  const { job, now } = Route.useLoaderData()
  if (!job)
    return (
      <>
        <PageHeader title="A change to the lakehouse" />
        <PageBody>
          <EmptyState title="Only admins see this">
            It changes the services, the backups or phlo itself.
          </EmptyState>
        </PageBody>
      </>
    )
  return <One key={jobId} env={env} first={job} opened={now} />
}

function One({
  env,
  first,
  opened,
}: {
  env: Env
  first: HostJobWithLines
  opened: string
}) {
  const zone = useTimeZone()
  const { value, failing } = useJob(env, first.id, first)
  const job = value ?? first
  const state = jobState(job)
  const { going } = job
  const now = useNow(opened, !isOver(job))
  return (
    <>
      <PageHeader
        crumbs={[placeOf(job)]}
        title={jobWords(job).doing}
        meta={stands[state]}
      />
      <Top env={env} job={job} now={now} away={failing} />
      {state === 'running' && going?.share != null ? (
        <div className="shrink-0 border-b border-line px-3 py-2.5">
          <ProgressBar label="How far it is" share={going.share} bad={0} />
        </div>
      ) : null}
      <FactStrip items={facts(job, zone, now)} />
      <Split
        name="work"
        side="slim"
        picked={false}
        stacks
        list={
          <>
            <ListStrip title="Steps">{sofar(job)}</ListStrip>
            {going?.steps.length ? (
              <StepList roomy steps={going.steps} />
            ) : (
              <ListPad>
                <Said>
                  {isOver(job)
                    ? 'It noted no steps.'
                    : failing
                      ? 'The steps show up here once these pages can see it again.'
                      : 'The steps show up here once it begins.'}
                </Said>
              </ListPad>
            )}
            <Earlier env={env} job={job} zone={zone} now={now} />
          </>
        }
        detail={
          <>
            <JobSaid job={job} />
            {going ? (
              <JobServices going={going} away={failing && !isOver(job)} />
            ) : null}
            <WhatIsNew env={env} job={job} />
            <Block title="What it says" flush>
              <JobLog job={job} tall />
            </Block>
          </>
        }
      />
    </>
  )
}

function titleOf(job: HostJob) {
  const words = jobWords(job)
  switch (jobState(job)) {
    case 'worked':
      return words.done
    case 'stopped':
      return 'It was stopped'
    case 'running':
      if (job.state === 'waiting') return 'Waiting for its turn'
      return (job.going && atStep(job.going)?.name) ?? 'Starting'
    default:
      return words.not
  }
}

/** What it is at or how it ended, and what someone can do about that. */
function Top({
  env,
  job,
  now,
  away,
}: {
  env: Env
  job: HostJob
  now: string
  away: boolean
}) {
  const { going } = job
  const place = placeOf(job)
  const item = { id: job.id, what: 'host_job' as const, job, run: null }
  return (
    <PickHeader
      mark={<StepMark state={jobState(job)} />}
      title={titleOf(job)}
      actions={
        <>
          {going?.can_stop && !going.stopping && !away ? (
            <StopWork env={env} item={item} variant="outline" />
          ) : null}
          <WorkAgain env={env} item={item} />
          {isOver(job) ? (
            <Link
              to={place.to}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Go to {place.label}
            </Link>
          ) : null}
        </>
      }
    >
      {summary(job, now, away)}
    </PickHeader>
  )
}

function summary(job: HostJob, now: string, away: boolean) {
  if (isOver(job))
    return jobState(job) === 'worked'
      ? `It took ${lasted(job, now)}.`
      : `It ended after ${lasted(job, now)}.`
  if (away)
    return 'These pages lost sight of it for a moment, which can happen while services restart. It goes on.'
  if (job.left_alone) return jobAbout(job, now)
  const fetched = job.going && fetchedWords(job.going)
  return [
    fetched && `Downloaded ${fetched}.`,
    'It goes on if you leave this page.',
    opensItsPage(job.kind) &&
      'These pages can go away for a while, and come back by themselves.',
  ]
    .filter(Boolean)
    .join(' ')
}

const lasted = ({ started_at: from, finished_at: to }: HostJob, now: string) =>
  from ? took((Date.parse(to ?? now) - Date.parse(from)) / 1000) : 'no time'

function facts(job: HostJob, zone: string, now: string): Array<Fact> {
  const { started_at: start, finished_at: end, going } = job
  const usual = going?.usual_seconds
  return [
    ['Asked for by', whoAsked({ mine: false, asked_by: job.asked_by })],
    ['Started', start ? moment(start, zone, now) : 'Not yet'],
    [end ? 'Took' : 'So far', start ? sentence(lasted(job, now)) : 'Nothing'],
    end
      ? ['Ended', moment(end, zone, now)]
      : ['Mostly takes', usual ? took(usual) : 'Not known yet'],
  ]
}

/** How many of its steps are behind it. */
function sofar({ going }: HostJob) {
  const steps = going?.steps ?? []
  const at = going && atStep(going)
  if (at) return at.of ? `${at.number} of ${at.of}` : `At number ${at.number}`
  return steps.length ? counted(steps.length, 'step') : null
}

/** The same thing at other times, newest first. */
function Earlier({
  env,
  job,
  zone,
  now,
}: {
  env: Env
  job: HostJob
  zone: string
  now: string
}) {
  const navigate = Route.useNavigate()
  const { value } = useRead(['host-jobs', env], () =>
    getHostJobs({ data: { env } }),
  )
  const others = (value?.items ?? [])
    .filter(({ id, kind }) => kind === job.kind && id !== job.id)
    .slice(0, 8)
  if (!others.length) return null
  return (
    <>
      <ListStrip title="Other times" />
      <PickLines label="Other times">
        {others.map((one) => (
          <PickLine
            key={one.id}
            mark={<StepMark state={jobState(one)} />}
            title={moment(one.asked_at, zone, now)}
            when={one.started_at ? sentence(lasted(one, now)) : undefined}
            picked={false}
            onPick={() =>
              void navigate({ to: '/work/$jobId', params: { jobId: one.id } })
            }
          >
            {jobState(one) === 'worked'
              ? jobWords(one).done
              : jobAbout(one, now)}
          </PickLine>
        ))}
      </PickLines>
    </>
  )
}

/** Something to read while an upgrade goes on, as long as the plan of it is known. */
function WhatIsNew({ env, job }: { env: Env; job: HostJob }) {
  const { token } = job.details
  const upgrades =
    job.kind === 'upgrades.apply' || job.kind === 'upgrades.packages'
  const { value } = useRead(
    ['upgrades', env],
    () => getUpgrades({ data: { env } }),
    upgrades,
    { withPage: false },
  )
  const { plan, newer } = value?.result ?? {}
  const notes = [plan, newer].find((one) => one?.token === token)?.whats_new
  return upgrades && notes ? <WhatsNewBlock notes={notes} /> : null
}
