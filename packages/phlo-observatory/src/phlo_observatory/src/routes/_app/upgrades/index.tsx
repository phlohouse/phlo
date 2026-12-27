/** Which phlo this lakehouse runs, what a newer one would change, and how upgrades went. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { FromATerminal, HostProgress } from '@/components/host/change-dialog'
import { ListTop } from '@/components/host/list-top'
import { NotSeen } from '@/components/host/not-seen'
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
import { Notice, Said } from '@/components/ui/notice'
import {
  BackToList,
  ListPad,
  ListStrip,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { getHostJobs } from '@/lib/data/api/host'
import { getUpgrades } from '@/lib/data/api/upgrades'
import { markOf } from '@/lib/marks'
import { moment, useTimeZone } from '@/lib/time'
import { done, headline, outcome, when } from '@/lib/upgrades'
import { useHostJob } from '@/lib/use-host-job'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import type { HostJobs } from '@/lib/data/api/host'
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
  const search = useHostJob(env, again)
  const busy = ask !== null || search.busy
  useRefresh(look?.looking ? 2 : 30, look !== null && !busy)
  const result = look?.result
  return (
    <>
      <PageHeader
        title="Upgrades"
        meta={result?.release ? `phlo ${result.release}` : undefined}
        actions={<Actions look={look} search={search} env={env} />}
      />
      {look?.result ? (
        <Seen
          look={look}
          result={look.result}
          host={host}
          search={search}
          busy={busy}
          onAsk={setAsk}
          zone={zone}
          now={now}
        />
      ) : (
        <PageBody>
          {look ? (
            <NotSeen what="the upgrades" look={look} />
          ) : (
            <EmptyState title="Only admins see the upgrades">
              An upgrade stops the whole lakehouse for some minutes.
            </EmptyState>
          )}
        </PageBody>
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

/** What there is to upgrade to, for each kind of lakehouse. */
function Seen({
  look,
  result,
  host,
  search,
  busy,
  onAsk,
  zone,
  now,
}: {
  look: UpgradesLook
  result: Upgrades
  host: HostJobs | null
  search: Asked
  busy: boolean
  onAsk: (ask: UpgradeAsk) => void
  zone: string
  now: string
}) {
  const { newer, not_possible: why, command } = result
  const helperRuns = look.helper.running
  const disabled = !helperRuns || busy
  const above = (
    <>
      <ListTop look={look} host={host} busy={busy} />
      <Search search={search} />
    </>
  )
  const shared = { above, zone, now, disabled, helperRuns }
  if (!why) return <Found found={result} onAsk={onAsk} {...shared} />
  if (newer)
    return (
      <NewerPane
        newer={newer}
        onStart={() => onAsk({ what: 'packages', newer })}
        {...shared}
      />
    )
  if (!command)
    return (
      <PageBody>
        <EmptyState title="phlo cannot upgrade this lakehouse from here">
          {why}
        </EmptyState>
      </PageBody>
    )
  const { title, more } = headline(result, now)
  return (
    <>
      {above}
      <PageBody>
        <EmptyState title={title}>
          {more} {why}
        </EmptyState>
        <FromATerminal
          command="phlo upgrade plan"
          helperRuns={helperRuns}
          onRun={disabled ? null : () => void search.ask(looking)}
        />
      </PageBody>
    </>
  )
}

const looking = { kind: 'upgrades.plan', details: {} }

type Asked = ReturnType<typeof useHostJob>

function Actions({
  look,
  search,
  env,
}: {
  look: UpgradesLook | null
  search: Asked
  env: Env
}) {
  if (!look) return null
  return (
    <>
      <Link
        to="/upgrades/move"
        search={{ env }}
        className={buttonVariants({ variant: 'outline' })}
      >
        Move to another stack
      </Link>
      <LookAgain look={look} search={search} />
    </>
  )
}

function LookAgain({ look, search }: { look: UpgradesLook; search: Asked }) {
  if (!look.result) return null
  const { plan, newer, not_possible: why, command } = look.result
  if (why && !command) return null
  const found = plan ?? newer
  return (
    <Button
      variant={found ? 'outline' : 'default'}
      disabled={!look.helper.running || search.busy}
      onClick={() => void search.ask(looking)}
    >
      {found ? 'Look again' : 'Look for a newer phlo'}
    </Button>
  )
}

/** Looking takes a while: it finds the packages and compares every service file. */
function Search({ search: { job, busy, away, error } }: { search: Asked }) {
  if (error)
    return (
      <Notice tone="bad" strip>
        {error}
      </Notice>
    )
  return busy || job?.state === 'failed' ? (
    <ListPad>
      <HostProgress
        job={job}
        away={away}
        doing="Looking for a newer phlo and what is new in it"
        done="Done."
      />
    </ListPad>
  ) : null
}

function Found({
  found,
  above,
  zone,
  now,
  disabled,
  helperRuns,
  onAsk,
}: {
  found: Upgrades
  above: React.ReactNode
  zone: string
  now: string
  disabled: boolean
  helperRuns: boolean
  onAsk: (ask: UpgradeAsk) => void
}) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const { plan } = found
  const past = done(found.upgrades)
  const tokens = [
    ...(plan ? [plan.token] : []),
    ...past.map((one) => one.token),
  ]
  const picking = usePicked(tokens, (token) => token, pick, open)
  const { title, more } = headline(found, now)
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
          <ListPad>
            <p className="m-0 text-[13px] font-medium">{title}</p>
            <Said>{more}</Said>
          </ListPad>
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
                    : 'Nothing has changed yet'}
                </PickLine>
              </PickLines>
            </>
          ) : null}
          {past.length ? (
            <>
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
          ) : null}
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
