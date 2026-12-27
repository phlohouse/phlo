/** Which phlo this lakehouse runs, what a newer one would change, and how upgrades went. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { FromATerminal, Steps } from '@/components/host/change-dialog'
import { GoingOn } from '@/components/host/going-on'
import { NotSeen, SeenBefore } from '@/components/host/not-seen'
import { UpgradeDialog } from '@/components/host/upgrade-changes'
import {
  NewerPane,
  PlanPane,
  UpgradePane,
} from '@/components/host/upgrade-pane'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import {
  BackToList,
  ListPad,
  ListStrip,
  Pane,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { getHostJobs, isOver } from '@/lib/data/api/host'
import { getUpgrades } from '@/lib/data/api/upgrades'
import { markOf } from '@/lib/marks'
import { moment, useTimeZone } from '@/lib/time'
import { done, headline, newerWords, outcome, when } from '@/lib/upgrades'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { useUpdateCheck } from '@/lib/use-update-check'
import { sentence } from '@/lib/words'
import type { HostJobs } from '@/lib/data/api/host'
import type { UpdateCheck } from '@/lib/use-update-check'
import type { UpgradeAsk } from '@/components/host/upgrade-changes'
import type { Env } from '@/lib/data/types'
import type { Upgrades, UpgradesLook } from '@/lib/data/api/upgrades'

export const Route = createFileRoute('/_app/upgrades/')({
  validateSearch: z.object({
    /** The plan or the past upgrade beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [look, host] = await Promise.all([
      getUpgrades({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { look, host, now: new Date().toISOString() }
  },
  head: () => ({ meta: [{ title: 'Upgrades · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: UpgradesPage,
})

function UpgradesPage() {
  const { look, host, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const zone = useTimeZone()
  const [ask, setAsk] = React.useState<UpgradeAsk | null>(null)
  const again = () => void router.invalidate()
  const check = useUpdateCheck({ env, look, host, now, paused: ask !== null })
  useRefresh(
    look?.looking || check.checking ? 2 : 30,
    look !== null && ask === null,
  )
  const result = look?.result
  return (
    <>
      <PageHeader
        title="Upgrades"
        meta={result?.release ? `phlo ${result.release}` : undefined}
        actions={<Actions look={look} check={check} env={env} />}
      />
      {look?.result ? (
        <Seen
          look={look}
          result={look.result}
          host={host}
          check={check}
          busy={ask !== null || check.checking}
          onAsk={setAsk}
          zone={zone}
          now={now}
        />
      ) : (
        <NotYet look={look} check={check} />
      )}
      {ask ? (
        <UpgradeDialog
          env={env}
          ask={ask}
          zone={zone}
          helperRuns={look?.helper.running ?? false}
          onClose={() => {
            setAsk(null)
            again()
          }}
          onDone={again}
        />
      ) : null}
    </>
  )
}

/** There is no answer of the lakehouse's computer to show. */
function NotYet({
  look,
  check,
}: {
  look: UpgradesLook | null
  check: UpdateCheck
}) {
  if (look?.helper.running && (look.looking || !look.said))
    return (
      <Pane>
        <Checking check={check} />
      </Pane>
    )
  return (
    <PageBody>
      {look ? (
        <NotSeen what="the upgrades" look={look} />
      ) : (
        <EmptyState title="Only admins see the upgrades">
          An upgrade stops the whole lakehouse for some minutes.
        </EmptyState>
      )}
    </PageBody>
  )
}

/** One thing at a time: a check that is going on, or what the last one found. */
function Seen({
  look,
  result,
  host,
  check,
  busy,
  onAsk,
  zone,
  now,
}: {
  look: UpgradesLook
  result: Upgrades
  host: HostJobs | null
  check: UpdateCheck
  busy: boolean
  onAsk: (ask: UpgradeAsk) => void
  zone: string
  now: string
}) {
  const { plan, newer, not_possible: why } = result
  const past = done(result.upgrades)
  if (!canUpgrade(result))
    return (
      <PageBody>
        <EmptyState title="phlo cannot upgrade this lakehouse from here">
          {why}
        </EmptyState>
      </PageBody>
    )
  const helperRuns = look.helper.running
  const shared = { zone, now, helperRuns, disabled: !helperRuns || busy }
  const above = (
    <Above
      look={look}
      host={host}
      check={check}
      busy={busy}
      found={Boolean(plan ?? newer)}
      zone={zone}
    />
  )
  const state = check.checking ? (
    <Checking check={check} />
  ) : newer ? (
    <NewerPane
      newer={newer}
      onStart={() => onAsk({ what: 'packages', newer })}
      {...shared}
    />
  ) : plan && !past.length ? (
    <PlanPane
      plan={plan}
      onStart={() => onAsk({ what: 'apply', plan })}
      {...shared}
    />
  ) : plan ? null : (
    <NothingToDo result={result} check={check} {...shared} />
  )
  return past.length ? (
    <WithPast
      above={
        <>
          {above}
          {state}
        </>
      }
      plan={check.checking ? null : plan}
      past={past}
      onAsk={onAsk}
      {...shared}
    />
  ) : (
    <Pane>
      {above}
      {state}
    </Pane>
  )
}

const canUpgrade = ({ not_possible: why, command }: Upgrades) =>
  !why || command !== null

/** What someone has to know before they believe what is below it. */
function Above({
  look,
  host,
  check: { checking, problem },
  busy,
  found,
  zone,
}: {
  look: UpgradesLook
  host: HostJobs | null
  check: UpdateCheck
  busy: boolean
  found: boolean
  zone: string
}) {
  return (
    <>
      {busy ? null : <GoingOn jobs={host?.items} strip />}
      <SeenBefore look={look} zone={zone} />
      {found && problem && !checking ? (
        <Notice tone="warn" strip>
          phlo could not check again, so there can be a newer one than this.{' '}
          {sentence(problem)}
        </Notice>
      ) : null}
    </>
  )
}

function Actions({
  look,
  check,
  env,
}: {
  look: UpgradesLook | null
  check: UpdateCheck
  env: Env
}) {
  if (!look) return null
  const { result, helper } = look
  return (
    <>
      <Link
        to="/upgrades/move"
        search={{ env }}
        className={buttonVariants({ variant: 'outline' })}
      >
        Move to another stack
      </Link>
      {result && canUpgrade(result) ? (
        <Button
          variant="outline"
          disabled={!helper.running || check.checking}
          onClick={check.again}
        >
          Check again
        </Button>
      ) : null}
    </>
  )
}

function Checking({ check: { job, away } }: { check: UpdateCheck }) {
  return (
    <>
      <PickHeader
        mark={<StateMark tone="now" />}
        title="Checking for a newer phlo"
      >
        {away
          ? 'These pages lost sight of it for a moment. It goes on.'
          : job?.state === 'waiting'
            ? 'It starts when the lakehouse’s computer is ready with what it does now.'
            : 'It goes on if you leave this page. Nothing is installed.'}
      </PickHeader>
      <ListPad>
        <Steps
          lines={job?.lines.length ? job.lines : ['Starting']}
          state={job && isOver(job) ? job.state : 'running'}
        />
      </ListPad>
    </>
  )
}

/** There is no newer phlo, or nobody could find out. */
function NothingToDo({
  result,
  check,
  zone,
  now,
  disabled,
  helperRuns,
}: {
  result: Upgrades
  check: UpdateCheck
  zone: string
  now: string
  disabled: boolean
  helperRuns: boolean
}) {
  const { title, more, newest } = headline(result, zone, now)
  return (
    <>
      {check.problem ? (
        <>
          <PickHeader
            mark={<StateMark tone="bad" />}
            title="phlo could not check for a newer version"
          >
            {more}
          </PickHeader>
          <Notice tone="bad" strip className="whitespace-pre-line">
            {sentence(check.problem)}
          </Notice>
        </>
      ) : (
        <PickHeader
          mark={<StateMark tone={newest ? 'ok' : 'none'} />}
          title={title}
        >
          {more}
        </PickHeader>
      )}
      <ListPad>
        <FromATerminal
          command="phlo upgrade plan"
          helperRuns={helperRuns}
          onRun={disabled ? null : check.again}
        />
      </ListPad>
    </>
  )
}

/** What can be started now, and how the upgrades before went. */
function WithPast({
  above,
  plan,
  past,
  zone,
  now,
  disabled,
  helperRuns,
  onAsk,
}: {
  above: React.ReactNode
  plan: Upgrades['plan']
  past: Upgrades['upgrades']
  zone: string
  now: string
  disabled: boolean
  helperRuns: boolean
  onAsk: (ask: UpgradeAsk) => void
}) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const tokens = [
    ...(plan ? [plan.token] : []),
    ...past.map((one) => one.token),
  ]
  const picking = usePicked(tokens, (token) => token, pick, open)
  const upgrade = past.find(({ token }) => token === picking.id)
  const steps = {
    previous: picking.previous,
    next: picking.next,
    onBack: back,
  }
  return (
    <Split
      name="upgrades"
      picked={pick !== undefined}
      list={
        <>
          {above}
          {plan ? (
            <>
              <ListStrip title="Ready to start" />
              <PickLines label="Ready to start">
                <PickLine
                  mark={<StateMark tone="now" />}
                  title={`${plan.from} to ${plan.to}`}
                  when={moment(plan.created_at, zone, now)}
                  picked={picking.id === plan.token}
                  onPick={() => open(plan.token)}
                >
                  {plan.blockers.length
                    ? 'Something has to be sorted out first'
                    : newerWords(plan).title}
                </PickLine>
              </PickLines>
            </>
          ) : null}
          <ListStrip title="Upgrades before" />
          <PickLines label="Upgrades before">
            {past.map((one) => {
              const { words, tone } = outcome(one)
              return (
                <PickLine
                  key={one.token}
                  mark={<StateMark tone={markOf(tone)} />}
                  title={`${one.from} to ${one.to}`}
                  when={when(one, zone, now)}
                  picked={picking.id === one.token}
                  onPick={() => open(one.token)}
                >
                  {words}
                </PickLine>
              )
            })}
          </PickLines>
        </>
      }
      detail={
        plan && picking.id === plan.token ? (
          <PlanPane
            plan={plan}
            zone={zone}
            now={now}
            disabled={disabled}
            helperRuns={helperRuns}
            onStart={() => onAsk({ what: 'apply', plan })}
            {...steps}
          />
        ) : upgrade ? (
          <UpgradePane
            upgrade={upgrade}
            zone={zone}
            now={now}
            onBackTo={() => onAsk({ what: 'back', upgrade })}
            {...steps}
          />
        ) : pick ? (
          <ListPad>
            <BackToList onBack={back} />
            <EmptyState title="Nothing to show">
              This upgrade is not there any more.
            </EmptyState>
          </ListPad>
        ) : undefined
      }
    />
  )
}
