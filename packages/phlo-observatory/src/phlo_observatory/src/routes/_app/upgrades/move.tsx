/** Moves the lakehouse to a smaller or larger stack, with all its tables. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { PageTitle } from '@/components/activity/panel'
import { Bullets, FromATerminal } from '@/components/host/change-dialog'
import { GoingOn } from '@/components/host/going-on'
import { HowItWent } from '@/components/host/how-it-went'
import { NotSeen, SeenBefore } from '@/components/host/not-seen'
import { MoveDetails, MoveDialog } from '@/components/host/stack-move'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import { SidePanel, SideSection } from '@/components/ui/side'
import { DataTable } from '@/components/ui/table'
import { Segmented } from '@/components/ui/toggle-group'
import { getHostJobs } from '@/lib/data/api/host'
import { getMoves } from '@/lib/data/api/moves'
import { obstacle, outcome } from '@/lib/moves'
import { moment, useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { sentence } from '@/lib/words'
import type { MoveAsk } from '@/components/host/stack-move'
import type { Column } from '@/components/ui/table'
import type { MovesLook, Stack, StackMove } from '@/lib/data/api/moves'

export const Route = createFileRoute('/_app/upgrades/move')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps: { env } }) => {
    const [look, host] = await Promise.all([
      getMoves({ data: { env } }),
      getHostJobs({ data: { env } }).catch(() => null),
    ])
    return { look, host, now: new Date().toISOString() }
  },
  head: () => ({ meta: [{ title: 'Move to another stack · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: MovePage,
})

/** The stack of now and the one that is picked: the next larger one to begin with. */
function usePicked(look: MovesLook | null) {
  const [name, pick] = React.useState<string | null>(null)
  const stacks = look?.result?.stacks ?? []
  const at = stacks.findIndex((stack) => stack.name === look?.result?.stack)
  const here = stacks.at(at)
  if (at < 0 || !here || look?.result?.not_possible) return null
  const others = stacks.filter((stack) => stack !== here)
  const picked =
    others.find((stack) => stack.name === name) ??
    stacks[at + 1] ??
    stacks[at - 1]
  return picked ? { here, others, picked, pick } : null
}

type Picked = NonNullable<ReturnType<typeof usePicked>>

function MovePage() {
  const { look, host, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const zone = useTimeZone()
  const [ask, setAsk] = React.useState<MoveAsk | null>(null)
  const picked = usePicked(look)
  const again = () => void router.invalidate()
  useRefresh(look?.looking ? 2 : 30, look !== null && !ask)
  return (
    <>
      <PageHeader
        crumbs={[
          { label: 'Lakehouse', to: '/services' },
          { label: 'Upgrades', to: '/upgrades' },
        ]}
        title="Move to another stack"
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row lg:overflow-hidden">
        <PageBody className="lg:px-8 lg:py-7">
          {ask ? null : <GoingOn jobs={host?.items} />}
          <Body
            look={look}
            picked={picked}
            zone={zone}
            now={now}
            onAsk={setAsk}
          />
        </PageBody>
        {picked ? (
          <Start
            here={picked.here}
            to={picked.picked}
            helperRuns={look?.helper.running ?? false}
            onStart={() => setAsk({ what: 'go', to: picked.picked })}
          />
        ) : null}
      </div>
      {ask ? (
        <MoveDialog
          env={env}
          ask={ask}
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

function Body({
  look,
  picked,
  zone,
  now,
  onAsk,
}: {
  look: MovesLook | null
  picked: Picked | null
  zone: string
  now: string
  onAsk: (ask: MoveAsk) => void
}) {
  if (!look)
    return (
      <EmptyState title="Only admins move the lakehouse">
        A move stops everything while the tables are copied.
      </EmptyState>
    )
  if (!look.result) return <NotSeen what="the stacks" look={look} />
  const { moves, not_possible: why, stack } = look.result
  const why_not = picked ? obstacle(picked.picked) : null
  return (
    <>
      <PageTitle
        title={
          stack
            ? `This lakehouse is a ${stack}`
            : 'phlo cannot tell which stack this is'
        }
      >
        {why ??
          'Grow or shrink without starting again. Your tables, what is loaded and your pipelines come with you.'}
      </PageTitle>
      <SeenBefore look={look} zone={zone} />
      {picked ? (
        <>
          <Segmented
            aria-label="Move to"
            className="self-start"
            value={picked.picked.name}
            onValueChange={picked.pick}
            options={picked.others.map(({ name }) => ({
              value: name,
              label: `To a ${name}`,
            }))}
          />
          {why_not ? <Notice tone="bad">{why_not}</Notice> : null}
          <MoveDetails now={picked.here} after={picked.picked} />
        </>
      ) : null}
      {moves.length ? (
        <section className="flex min-w-0 flex-col gap-2.5">
          <Heading level={2}>Moves before</Heading>
          <DataTable
            label="Moves before"
            rows={moves}
            rowKey={({ id }) => id}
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
  onAsk: (ask: MoveAsk) => void,
): Array<Column<StackMove>> {
  return [
    {
      key: 'move',
      head: 'Move',
      heads: true,
      width: '160px',
      cell: ({ source, target }) => `${sentence(source)} to ${target}`,
    },
    {
      key: 'when',
      head: 'When',
      width: '130px',
      cell: ({ started_at: at }) => moment(at, zone, now),
    },
    {
      key: 'how',
      head: 'How it went',
      phone: 'line',
      wrap: true,
      cell: (move) => <HowItWent outcome={outcome(move)} />,
    },
    {
      key: 'back',
      head: <span className="sr-only">Go back</span>,
      width: '190px',
      cell: (move) =>
        move.can_undo ? (
          <Button
            variant="outline"
            size="sm"
            onClick={() => onAsk({ what: 'back', move })}
          >
            Go back to the {move.source}
          </Button>
        ) : null,
    },
  ]
}

function Start({
  here,
  to,
  helperRuns,
  onStart,
}: {
  here: Stack
  to: Stack
  helperRuns: boolean
  onStart: () => void
}) {
  return (
    <SidePanel aria-label="Start the move" from="xl">
      <SideSection title="Nothing has changed yet">
        <p className="m-0 text-text-2">
          Everything is offline while it runs. Each table is compared with the
          original afterwards.
        </p>
        <Button
          disabled={!helperRuns || obstacle(to) !== null}
          onClick={onStart}
        >
          {`Move to a ${to.name}`}
        </Button>
        <Said>Only admins can do this. It is recorded in the audit log.</Said>
      </SideSection>
      <SideSection title="What comes with you">
        <Bullets
          points={[
            'Every table and every row',
            'Views',
            'Which days are loaded, so that nothing loads twice',
            'Passwords and run logs',
          ]}
        />
      </SideSection>
      <SideSection title="What stays behind">
        <Bullets
          points={[
            'Older versions of each table. The old stack keeps them until you delete it.',
            ...(here.containers === to.containers
              ? []
              : ['Incidents, query history and the settings of these pages']),
          ]}
        />
      </SideSection>
      <SideSection title="If you change your mind">
        <p className="m-0 text-text-2">
          Go straight back, as long as nothing new has loaded. After that, move
          back and bring the new rows with you.
        </p>
      </SideSection>
      <FromATerminal
        command={`phlo migrate stack ${to.name}`}
        helperRuns={helperRuns}
      />
    </SidePanel>
  )
}
