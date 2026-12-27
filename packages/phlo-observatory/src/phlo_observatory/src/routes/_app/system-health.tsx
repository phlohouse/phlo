/** How much memory, processor and disk is left on what the lakehouse runs on. */
import * as React from 'react'
import { createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { HealthPane } from '@/components/host/health-pane'
import { NotSeen } from '@/components/host/not-seen'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Meter, StateMark } from '@/components/ui/marks'
import {
  BackToList,
  ListPad,
  ListStrip,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import {
  getHostHealth,
  getHostJobs,
  getHostServices,
} from '@/lib/data/api/host'
import {
  linesOf,
  machineNames,
  percent,
  runningShort,
} from '@/lib/system-health'
import { clock, useTimeZone } from '@/lib/time'
import { usePick } from '@/lib/use-pick'
import { useRefresh } from '@/lib/use-refresh'
import { counted } from '@/lib/words'
import type { HealthLine } from '@/lib/system-health'

export const Route = createFileRoute('/_app/system-health')({
  validateSearch: z.object({
    /** The line beside the list, such as computer.memory. */
    pick: z.string().optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: async ({ deps }) => {
    const [health, services, host] = await Promise.all([
      getHostHealth({ data: deps }),
      getHostServices({ data: deps }),
      getHostJobs({ data: deps }).catch(() => null),
    ])
    return { health, services, host, now: new Date().toISOString() }
  },
  staleTime: 5_000,
  head: () => ({ meta: [{ title: 'System health · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: SystemHealthPage,
})

function SystemHealthPage() {
  const { health, services, host, now } = Route.useLoaderData()
  const { env, pick } = Route.useSearch()
  const { open, back } = usePick(pick)
  const zone = useTimeZone()
  // The first look asks the computer to look, and the next one has the answer.
  useRefresh(health.seen_at && services.seen_at ? 10 : 4)
  const { machines } = health
  // The worst comes up first when nothing is picked.
  const [short] = runningShort(health)
  const lines = machines.flatMap(linesOf)
  const picking = usePicked(lines, ({ id }) => id, pick ?? short?.id, open)
  const last = machines.at(-1)
  return (
    <>
      <PageHeader
        title="System health"
        meta={health.seen_at ? `At ${clock(health.seen_at, zone)}` : undefined}
      />
      {lines.length ? (
        <Split
          name="system-health"
          picked={pick !== undefined}
          list={machines.map((machine) => (
            <React.Fragment key={machine.id}>
              <ListStrip title={machineNames[machine.id]}>
                {machine.cores === null ? null : counted(machine.cores, 'core')}
              </ListStrip>
              <PickLines label={machineNames[machine.id]}>
                {linesOf(machine).map((line) => (
                  <Line
                    key={line.id}
                    line={line}
                    picked={line.id === picking.id}
                    onPick={() => open(line.id)}
                  />
                ))}
              </PickLines>
            </React.Fragment>
          ))}
          detail={
            picking.row ? (
              <HealthPane
                key={picking.row.id}
                env={env}
                line={picking.row}
                // Containers all run on the last one, which is often the only one.
                services={
                  picking.row.machine.id === last?.id ? services.items : null
                }
                now={now}
                previous={picking.previous}
                next={picking.next}
                onBack={back}
              />
            ) : (
              <ListPad>
                <BackToList onBack={back} />
                <EmptyState title="Nothing to show">
                  There is no {pick} here.
                </EmptyState>
              </ListPad>
            )
          }
        />
      ) : (
        <PageBody>
          {host ? (
            <NotSeen
              what="how full the computer is"
              look={{ helper: host.helper, looking: true, said: null }}
            />
          ) : (
            <EmptyState title="Nothing is known yet">
              phlo reads this on the lakehouse’s computer. If it stays empty, an
              admin can start phlo’s helper there.
            </EmptyState>
          )}
        </PageBody>
      )}
    </>
  )
}

const Line = ({
  line,
  picked,
  onPick,
}: {
  line: HealthLine
  picked: boolean
  onPick: () => void
}) => (
  <PickLine
    mark={<StateMark tone={line.mark} />}
    title={line.title}
    marks={
      line.share === null ? null : <Meter share={line.share} tone={line.mark} />
    }
    when={line.share === null ? null : percent(line.share)}
    picked={picked}
    onPick={onPick}
  >
    {line.says}
  </PickLine>
)
