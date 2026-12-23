/** Which phlo this lakehouse runs, what a newer one would change, and how upgrades went. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { PageTitle } from '@/components/activity/panel'
import { HostProgress } from '@/components/host/change-dialog'
import { GoingOn } from '@/components/host/going-on'
import { HowItWent } from '@/components/host/how-it-went'
import { NotSeen, SeenBefore } from '@/components/host/not-seen'
import { UpgradeDialog } from '@/components/host/upgrade-changes'
import { PlanDetails } from '@/components/host/upgrade-plan'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button, buttonVariants } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import { SidePanel, SideSection } from '@/components/ui/side'
import { DataTable } from '@/components/ui/table'
import { getHostJobs } from '@/lib/data/api/host'
import { getUpgrades } from '@/lib/data/api/upgrades'
import { moment, useTimeZone } from '@/lib/time'
import { done, headline, outcome, warnings, when } from '@/lib/upgrades'
import { useHostJob } from '@/lib/use-host-job'
import { useRefresh } from '@/lib/use-refresh'
import type { UpgradeAsk } from '@/components/host/upgrade-changes'
import type { Column } from '@/components/ui/table'
import type { Env } from '@/lib/data/types'
import type {
  Upgrade,
  UpgradePlan,
  UpgradesLook,
} from '@/lib/data/api/upgrades'

export const Route = createFileRoute('/_app/upgrades/')({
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
  const plan = look?.result?.plan ?? null
  useRefresh(look?.looking ? 2 : 30, look !== null && !ask && !search.busy)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Lakehouse', to: '/services' }]}
        title="Upgrades"
        actions={<Actions look={look} search={search} env={env} />}
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        <PageBody className="lg:px-8 lg:py-7">
          {ask || search.busy ? null : <GoingOn jobs={host?.items} />}
          <Search search={search} />
          <Body look={look} zone={zone} now={now} onAsk={setAsk} />
        </PageBody>
        {plan ? (
          <Start
            plan={plan}
            zone={zone}
            now={now}
            disabled={search.busy}
            onStart={() => setAsk({ what: 'apply', plan })}
          />
        ) : null}
      </div>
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
  if (!look.result || look.result.not_possible) return null
  const { plan } = look.result
  return (
    <Button
      variant={plan ? 'outline' : 'default'}
      disabled={!look.helper.running || search.busy}
      onClick={() => void search.ask({ kind: 'upgrades.plan', details: {} })}
    >
      {plan ? 'Look again' : 'Look for a newer phlo'}
    </Button>
  )
}

/** Looking takes a while: it finds the packages and compares every service file. */
function Search({ search: { job, busy, away, error } }: { search: Asked }) {
  if (error) return <Notice tone="bad">{error}</Notice>
  return busy || job?.state === 'failed' ? (
    <HostProgress
      job={job}
      away={away}
      doing="Looking for a newer phlo and what it would change here"
      done="Done."
    />
  ) : null
}

function Body({
  look,
  zone,
  now,
  onAsk,
}: {
  look: UpgradesLook | null
  zone: string
  now: string
  onAsk: (ask: UpgradeAsk) => void
}) {
  if (!look)
    return (
      <EmptyState title="Only admins see the upgrades">
        An upgrade stops the whole lakehouse for some minutes.
      </EmptyState>
    )
  if (!look.result) return <NotSeen what="the upgrades" look={look} />
  const { plan, upgrades, not_possible: why } = look.result
  const past = done(upgrades)
  if (why)
    return (
      <PageTitle title="phlo cannot upgrade this lakehouse from here">
        {why}
      </PageTitle>
    )
  const { title, more } = headline(look.result, now)
  return (
    <>
      <PageTitle title={title}>{more}</PageTitle>
      <SeenBefore look={look} zone={zone} />
      {plan ? <PlanDetails plan={plan} /> : null}
      {past.length ? (
        <section className="flex min-w-0 flex-col gap-2.5">
          <Heading level={2}>Upgrades before</Heading>
          <DataTable
            label="Upgrades before"
            rows={past}
            rowKey={(upgrade) => upgrade.token}
            columns={columns(zone, now, onAsk)}
            stacks
          />
        </section>
      ) : null}
    </>
  )
}

function columns(
  zone: string,
  now: string,
  onAsk: (ask: UpgradeAsk) => void,
): Array<Column<Upgrade>> {
  return [
    {
      key: 'to',
      head: 'Upgrade',
      heads: true,
      width: '180px',
      cell: ({ from, to }) => `${from} to ${to}`,
    },
    {
      key: 'when',
      head: 'When',
      width: '130px',
      cell: (upgrade) => when(upgrade, zone, now),
    },
    {
      key: 'how',
      head: 'How it went',
      phone: 'line',
      wrap: true,
      cell: (upgrade) => <HowItWent outcome={outcome(upgrade)} />,
    },
    {
      key: 'back',
      head: <span className="sr-only">Go back</span>,
      width: '190px',
      cell: (upgrade) =>
        upgrade.can_go_back ? (
          <Button
            variant="outline"
            size="sm"
            onClick={() => onAsk({ what: 'back', upgrade })}
          >
            Go back to {upgrade.from}
          </Button>
        ) : null,
    },
  ]
}

/** What to know before pressing the button, and the button. */
function Start({
  plan,
  zone,
  now,
  disabled,
  onStart,
}: {
  plan: UpgradePlan
  zone: string
  now: string
  disabled: boolean
  onStart: () => void
}) {
  const blocked = plan.blockers.length > 0
  return (
    <SidePanel aria-label="Start the upgrade" from="xl">
      <SideSection title="Nothing has changed yet">
        <p className="m-0 text-text-2">
          This is from {moment(plan.created_at, zone, now)}. If someone changes
          the project’s settings or packages, look again.
        </p>
        <Button disabled={disabled || blocked} onClick={onStart}>
          Upgrade to {plan.to}
        </Button>
        {blocked ? (
          <Said tone="bad">Something has to be sorted out first.</Said>
        ) : null}
        {warnings(plan).map((warning) => (
          <Said key={warning} tone="warn">
            {warning}
          </Said>
        ))}
      </SideSection>
      <SideSection title="From a terminal">
        <CommandLine command={`phlo upgrade apply ${plan.token}`} />
      </SideSection>
    </SidePanel>
  )
}
