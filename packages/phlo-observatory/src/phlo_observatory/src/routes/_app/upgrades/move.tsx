/** Moves the lakehouse to a smaller or larger stack, with all its tables. */
import * as React from 'react'
import { createFileRoute, useRouter } from '@tanstack/react-router'
import { z } from 'zod'
import { ListTop } from '@/components/host/list-top'
import { NotSeen } from '@/components/host/not-seen'
import { MoveDialog } from '@/components/host/stack-move'
import { MovePane, StackPane } from '@/components/host/stack-pane'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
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
import { getMoves } from '@/lib/data/api/moves'
import { markOf } from '@/lib/marks'
import { outcome } from '@/lib/moves'
import { moment, useTimeZone } from '@/lib/time'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { sentence } from '@/lib/words'
import type { MoveAsk } from '@/components/host/stack-move'
import type { Moves } from '@/lib/data/api/moves'

export const Route = createFileRoute('/_app/upgrades/move')({
  validateSearch: z.object({
    /** The stack or the past move beside the list. */
    pick: z.string().optional().catch(undefined),
  }),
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

function MovePage() {
  const { look, host, now } = Route.useLoaderData()
  const { env } = Route.useSearch()
  const router = useRouter()
  const zone = useTimeZone()
  const [ask, setAsk] = React.useState<MoveAsk | null>(null)
  const again = () => void router.invalidate()
  const helperRuns = look?.helper.running ?? false
  useRefresh(look?.looking ? 2 : 30, look !== null && !ask)
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Upgrades', to: '/upgrades' }]}
        title="Move to another stack"
        meta={
          look?.result?.stack
            ? `This lakehouse is a ${look.result.stack}`
            : undefined
        }
      />
      {look?.result ? (
        <Found
          found={look.result}
          above={<ListTop look={look} host={host} busy={ask !== null} />}
          zone={zone}
          now={now}
          helperRuns={helperRuns}
          onAsk={setAsk}
        />
      ) : (
        <PageBody>
          {look ? (
            <NotSeen what="the stacks" look={look} />
          ) : (
            <EmptyState title="Only admins move the lakehouse">
              A move stops everything while the tables are copied.
            </EmptyState>
          )}
        </PageBody>
      )}
      {ask ? (
        <MoveDialog
          env={env}
          ask={ask}
          helperRuns={helperRuns}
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

/** The next larger stack is what most people come for. */
function first({ stacks, stack }: Moves) {
  const at = stacks.findIndex(({ name }) => name === stack)
  return (stacks.at(at + 1) ?? stacks.at(at - 1))?.name
}

function Found({
  found,
  above,
  zone,
  now,
  helperRuns,
  onAsk,
}: {
  found: Moves
  above: React.ReactNode
  zone: string
  now: string
  helperRuns: boolean
  onAsk: (ask: MoveAsk) => void
}) {
  const { pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const { stacks, moves, stack: current, not_possible: why } = found
  const ids = [...stacks.map(({ name }) => name), ...moves.map(({ id }) => id)]
  const picking = usePicked(ids, (id) => id, pick ?? first(found), open)
  const stack = stacks.find(({ name }) => name === picking.id)
  const move = moves.find(({ id }) => id === picking.id)
  const steps = {
    previous: picking.previous,
    next: picking.next,
    onBack: back,
  }
  return (
    <Split
      name="move"
      picked={pick !== undefined}
      list={
        <>
          {above}
          {why ? (
            <Notice tone="warn" strip>
              {why}
            </Notice>
          ) : null}
          <ListStrip title="Stacks, from small to large" />
          <PickLines label="Stacks">
            {stacks.map(({ name, who }) => (
              <PickLine
                key={name}
                mark={<StateMark tone={name === current ? 'ok' : 'none'} />}
                title={sentence(name)}
                when={name === current ? 'You are here' : undefined}
                picked={name === picking.id}
                onPick={() => open(name)}
              >
                {who}
              </PickLine>
            ))}
          </PickLines>
          {moves.length ? (
            <>
              <ListStrip title="Moves before" />
              <PickLines label="Moves before">
                {moves.map((one) => {
                  const { words, tone } = outcome(one)
                  return (
                    <PickLine
                      key={one.id}
                      mark={<StateMark tone={markOf(tone)} />}
                      title={`${sentence(one.source)} to ${one.target}`}
                      when={moment(one.started_at, zone, now)}
                      picked={one.id === picking.id}
                      onPick={() => open(one.id)}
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
        stack ? (
          <StackPane
            here={stacks.find(({ name }) => name === current)}
            stack={stack}
            helperRuns={helperRuns && !why}
            onMove={() => onAsk({ what: 'go', to: stack })}
            {...steps}
          />
        ) : move ? (
          <MovePane
            move={move}
            zone={zone}
            now={now}
            onBackTo={() => onAsk({ what: 'back', move })}
            {...steps}
          />
        ) : (
          <ListPad>
            <BackToList onBack={back} />
            <EmptyState title="Nothing to show">
              Pick a stack in the list.
            </EmptyState>
          </ListPad>
        )
      }
    />
  )
}
