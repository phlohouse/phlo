/** What phlo does by itself for the lakehouse, apart from the runs of its data. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { CommandLine } from '@/components/activity/command-line'
import { HelperGone } from '@/components/host/not-seen'
import { StartChange } from '@/components/host/start-change'
import { UpkeepOff, UpkeepTime } from '@/components/host/upkeep-time'
import { WatchOff, WatchSettings } from '@/components/host/upkeep-watch'
import { problemPlace } from '@/components/problems/line'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import {
  Block,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { getUpkeep } from '@/lib/data/api/upkeep'
import { moment } from '@/lib/time'
import { lastTime, markOf, markOfWatch, updateWords } from '@/lib/upkeep'
import { useHostJob } from '@/lib/use-host-job'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { sentence } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type { Upkeep, UpkeepJob, UpkeepWatch } from '@/lib/data/api/upkeep'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/upkeep')({
  validateSearch: z.object({
    /** The job beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => ({
    upkeep: await getUpkeep({ data: { env } }),
    now: new Date().toISOString(),
  }),
  head: () => ({ meta: [{ title: 'Upkeep · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: UpkeepPage,
})

/** What else happens, for the jobs that do more than look. */
const warnings: Partial<Record<string, Array<string>>> = {
  backups: ['Services can stop for a moment while the data is copied.'],
  tidy: ['You cannot go back to a deleted version of a table, or query it.'],
  'old-data': ['Only a backup from before brings deleted rows back.'],
}

type Ask =
  | { what: 'time' | 'off' | 'run'; job: UpkeepJob; from?: Element }
  | { what: 'watch'; watch: UpkeepWatch }
  | { what: 'watch-off'; watch: UpkeepWatch }

function UpkeepPage() {
  const { upkeep, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const [ask, setAsk] = React.useState<Ask | null>(null)
  const again = () => void router.invalidate()
  const busy = upkeep?.jobs.some(({ going }) => going !== null)
  useRefresh(busy ? 2 : 30, upkeep !== null && ask === null)
  const common = {
    env,
    helperRuns: upkeep?.running ?? false,
    onClose: () => {
      setAsk(null)
      again()
    },
    onDone: again,
  }
  return (
    <>
      <PageHeader title="Upkeep" />
      {upkeep ? (
        <Jobs env={env} upkeep={upkeep} now={now} onAsk={setAsk} />
      ) : (
        <PageBody>
          <EmptyState title="Only admins see what phlo does by itself">
            It looks for updates, makes backups and looks after the tables.
          </EmptyState>
        </PageBody>
      )}
      {ask && upkeep ? (
        ask.what === 'watch' ? (
          <WatchSettings watch={ask.watch} {...common} />
        ) : ask.what === 'watch-off' ? (
          <WatchOff watch={ask.watch} {...common} />
        ) : ask.what === 'time' ? (
          <UpkeepTime job={ask.job} zone={upkeep.timezone} {...common} />
        ) : ask.what === 'off' ? (
          <UpkeepOff job={ask.job} {...common} />
        ) : (
          <StartChange
            change={{
              kind: ask.job.kind,
              details: {},
              title: `${ask.job.title} now`,
              changes: [ask.job.about, ...(warnings[ask.job.name] ?? [])],
              stays: ['Its time for the next one.'],
              command: `phlo upkeep run ${ask.job.name}`,
              action: 'Do it now',
            }}
            from={ask.from}
            {...common}
          />
        )
      ) : null}
    </>
  )
}

function Jobs({
  env,
  upkeep,
  now,
  onAsk,
}: {
  env: Env
  upkeep: Upkeep
  now: string
  onAsk: (ask: Ask) => void
}) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const { jobs, watches, running, enabled, update } = upkeep
  const picking = usePicked<UpkeepJob | UpkeepWatch>(
    [...jobs, ...watches],
    ({ name }) => name,
    pick,
    open,
  )
  return (
    <Split
      name="upkeep"
      picked={pick !== undefined}
      list={
        <>
          {enabled ? running ? null : <HelperGone /> : <TurnedOff />}
          <ListPad>
            <Said>
              phlo does these by itself while it runs. They are not among your
              runs.
            </Said>
          </ListPad>
          <PickLines label="What phlo does by itself">
            {jobs.map((job) => (
              <PickLine
                key={job.name}
                mark={<StateMark tone={markOf(job)} />}
                title={job.title}
                picked={job.name === picking.id}
                onPick={() => open(job.name)}
              >
                {job.name === 'updates' && update
                  ? updateWords(update)
                  : (job.elsewhere ?? (job.when ? sentence(job.when) : 'Off'))}
              </PickLine>
            ))}
          </PickLines>
          <ListStrip title="About problems" />
          <PickLines label="What phlo does about problems">
            {watches.map((watch) => (
              <PickLine
                key={watch.name}
                mark={<StateMark tone={markOfWatch(watch)} />}
                title={watch.title}
                picked={watch.name === picking.id}
                onPick={() => open(watch.name)}
              >
                {watch.when ?? 'Off'}
              </PickLine>
            ))}
          </PickLines>
        </>
      }
      detail={
        picking.row && 'lacks' in picking.row ? (
          <WatchPane
            key={picking.row.name}
            env={env}
            watch={picking.row}
            running={running}
            zone={upkeep.timezone}
            now={now}
            onAsk={onAsk}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
          />
        ) : picking.row ? (
          <JobPane
            key={picking.row.name}
            env={env}
            job={picking.row}
            upkeep={upkeep}
            now={now}
            onAsk={onAsk}
            previous={picking.previous}
            next={picking.next}
            onBack={back}
          />
        ) : undefined
      }
    />
  )
}

const TurnedOff = () => (
  <Notice tone="warn" strip>
    phlo.yaml says <code>helper: false</code>, so phlo does none of these here.
  </Notice>
)

function JobPane({
  env,
  job,
  upkeep: { running, timezone: zone, update },
  now,
  onAsk,
  ...steps
}: Steps & {
  env: Env
  job: UpkeepJob
  upkeep: Upkeep
  now: string
  onAsk: (ask: Ask) => void
}) {
  const { says } = lastTime(job)
  const { last, cron, elsewhere } = job
  const here = running && !elsewhere
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markOf(job)} />}
        title={job.title}
        {...steps}
        actions={
          <>
            <RunNow env={env} job={job} can={here} onAsk={onAsk} />
            <Button
              variant="outline"
              disabled={!running}
              onClick={() => onAsk({ what: 'time', job })}
            >
              {cron ? 'Change the time' : 'Turn on'}
            </Button>
            {cron ? (
              <Button
                variant="ghost"
                disabled={!running}
                onClick={() => onAsk({ what: 'off', job })}
              >
                Turn off
              </Button>
            ) : null}
          </>
        }
      >
        {job.about}
      </PickHeader>
      {job.name === 'updates' && update ? (
        <Notice tone="info" strip>
          {updateWords(update)}.{' '}
          <Link to="/upgrades" search={{ env }}>
            See what it brings
          </Link>
        </Notice>
      ) : null}
      <FactStrip
        items={[
          ['When', job.when ? `${sentence(job.when)} (${zone})` : 'Off'],
          [
            'Next',
            !cron
              ? 'When someone asks'
              : here && job.next_at
                ? moment(job.next_at, zone, now)
                : 'Not here now',
          ],
          [
            'Last time',
            last?.finished_at
              ? `${says}, ${moment(last.finished_at, zone, now)}`
              : says,
          ],
        ]}
      />
      <Outcome env={env} job={job} />
      {job.name === 'backups' ? (
        <Block title="The backups themselves">
          <p className="m-0">
            How long they are kept, and where copies of them go, is with{' '}
            <Link to="/backups" search={{ env }}>
              the backups
            </Link>
            .
          </p>
        </Block>
      ) : null}
      {job.name === 'old-data' ? (
        <Block title="Which tables">
          <p className="m-0">
            A table says for itself how long it keeps its rows, with{' '}
            <code>retention</code> in its code or in phlo.yaml.
          </p>
        </Block>
      ) : null}
      <Block title="From a terminal">
        <CommandLine command={`phlo upkeep run ${job.name}`} />
      </Block>
    </>
  )
}

function WatchPane({
  env,
  watch,
  running,
  zone,
  now,
  onAsk,
  ...steps
}: Steps & {
  env: Env
  watch: UpkeepWatch
  running: boolean
  zone: string
  now: string
  onAsk: (ask: Ask) => void
}) {
  const { name, when, lacks, last, settings } = watch
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markOfWatch(watch)} />}
        title={watch.title}
        {...steps}
        actions={
          <>
            {when && !settings ? null : (
              <Button
                variant={when ? 'outline' : undefined}
                disabled={!running}
                onClick={() => onAsk({ what: 'watch', watch })}
              >
                {when ? 'Change' : 'Turn on'}
              </Button>
            )}
            {when ? (
              <Button
                variant="ghost"
                disabled={!running}
                onClick={() => onAsk({ what: 'watch-off', watch })}
              >
                Turn off
              </Button>
            ) : null}
          </>
        }
      >
        {watch.about}
      </PickHeader>
      {lacks ? <Lacks env={env} what={lacks} on={when !== null} /> : null}
      <FactStrip items={factsOf(watch, zone, now)} />
      {last ? (
        <Block
          title="What came of it"
          aside={
            last.problem_id ? (
              <Link {...problemPlace(last.problem_id, env)}>
                See the problem
              </Link>
            ) : null
          }
        >
          <Said tone={last.worked ? undefined : 'bad'}>{last.said}</Said>
        </Block>
      ) : null}
      <Block title="From a terminal">
        <CommandLine command={`phlo upkeep set ${name}`} />
      </Block>
    </>
  )
}

const Lacks = ({
  env,
  what,
  on,
}: {
  env: Env
  what: NonNullable<UpkeepWatch['lacks']>
  on: boolean
}) => (
  <Notice tone={on ? 'warn' : 'info'} strip>
    {what === 'assistant' ? (
      <>
        Flo is off.{' '}
        <Link to="/settings" search={{ env }}>
          Set it up
        </Link>
      </>
    ) : (
      'phlo makes no issues by itself now, so only earlier ones are left to close.'
    )}
  </Notice>
)

function factsOf(
  { when, settings, last }: UpkeepWatch,
  zone: string,
  now: string,
) {
  const facts: Array<[string, string]> = [['When', when ?? 'Off']]
  if (settings?.place) facts.push(['Where', settings.place])
  if (settings?.most_a_day)
    facts.push(['At most', `${settings.most_a_day} a day`])
  const says = last?.worked ? 'It worked' : 'It did not work'
  facts.push([
    'Last time',
    last ? `${says}, ${moment(last.at, zone, now)}` : 'Not yet',
  ])
  return facts
}

function Outcome({ env, job }: { env: Env; job: UpkeepJob }) {
  const { last, elsewhere } = job
  if (elsewhere)
    return (
      <Block title="Somewhere else">
        <p className="m-0">{elsewhere}</p>
      </Block>
    )
  if (!last) return null
  const { tone, says } = lastTime(job)
  return (
    <Block
      title="What came of it"
      aside={
        <Link
          to="/work/$jobId"
          params={{ jobId: last.job_id }}
          search={{ env }}
        >
          See all of it
        </Link>
      }
    >
      <Said tone={tone === 'bad' ? 'bad' : undefined}>
        {last.said ? sentence(last.said) : `${says}.`}
      </Said>
    </Block>
  )
}

/** A look changes nothing, so nobody is asked first whether it may start. */
function RunNow({
  env,
  job,
  can,
  onAsk,
}: {
  env: Env
  job: UpkeepJob
  can: boolean
  onAsk: (ask: Ask) => void
}) {
  const router = useRouter()
  const { busy, ask } = useHostJob(env, () => void router.invalidate())
  const at = busy || job.going !== null
  return (
    <Button
      disabled={!can || at}
      onClick={({ currentTarget: from }) =>
        job.kind === 'upgrades.check'
          ? void ask({ kind: job.kind, details: {} })
          : onAsk({ what: 'run', job, from })
      }
    >
      {at ? 'At it now' : 'Do it now'}
    </Button>
  )
}
