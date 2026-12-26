/** Starts, stops or restarts a service from any page that shows one. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { stoppedNeedsOf, upWithout } from '@/lib/services'
import { are, listed } from '@/lib/words'
import type { HostChange } from '@/components/host/change-dialog'
import type { HostJobs } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'
import type { ServiceNow } from '@/lib/services'

export type ServiceChange = 'start' | 'stop' | 'restart'
type Say = (id: string, all: Array<ServiceNow>) => HostChange

const DATA = 'Your data, settings and passwords.'
const OTHERS = 'The other services keep on.'

const start: Say = (id, all) => {
  const needs = stoppedNeedsOf(id, all)
  return {
    kind: 'services.start.chosen',
    details: { services: [id] },
    title: `Start ${id}`,
    changes: [
      `${id} starts. It is mostly ready within a minute or two.`,
      ...(needs.length
        ? [
            `${listed(needs)} ${are(needs.length, 'starts', 'start')} too, because ${id} needs ${are(needs.length, 'it', 'them')}.`,
          ]
        : []),
    ],
    stays: [DATA, OTHERS],
    command: `phlo services start --service ${id}`,
    action: `Start ${id}`,
    doing: `Starting ${id}`,
    done: `${id} started. The list shows how it is doing.`,
  }
}

const stop: Say = (id, all) => {
  const users = upWithout(id, all)
  return {
    kind: 'services.stop',
    details: { services: [id] },
    title: `Stop ${id}`,
    changes: [
      `${id} stops, and stays stopped until someone starts it again.`,
      users.length
        ? `${listed(users)} ${are(users.length, 'needs', 'need')} it. What ${are(users.length, 'it does', 'they do')} with it waits or fails until it is back.`
        : 'No other service that runs now needs it.',
      'A run that uses it fails, now or on a schedule, until it is back.',
    ],
    stays: [DATA, users.length ? 'No other service is stopped.' : OTHERS],
    command: `phlo services stop --service ${id}`,
    action: `Stop ${id}`,
    doing: `Stopping ${id}`,
    done: `${id} is stopped. Start it again from the same place.`,
  }
}

const restart: Say = (id) => ({
  kind: 'services.restart',
  details: { services: [id] },
  title: `Restart ${id}`,
  changes: [
    `${id} stops and starts again. What needs it waits or fails until it is back, mostly within a minute or two.`,
    'A run that is using it now can fail. Try such a run again afterwards.',
  ],
  stays: [DATA, OTHERS],
  command: `phlo services restart --service ${id}`,
  action: `Restart ${id}`,
  doing: `Restarting ${id}`,
  done: `${id} restarted. The list shows how it is doing.`,
})

const says: Record<ServiceChange, Say> = { start, stop, restart }

/**
 * The dialog that changes a service, and how to open it. While it is open the
 * page must not read itself again: a restart can take the API away, and the
 * page would go with it.
 */
export function useServiceChange(
  env: Env,
  host: HostJobs | null,
  all: Array<ServiceNow>,
) {
  const router = useRouter()
  // As it was when someone asked: the list changes while the dialog is open.
  const [change, setChange] = React.useState<HostChange | null>(null)
  const ask = (what: ServiceChange, id: string) =>
    setChange(says[what](id, all))
  return {
    going: change !== null,
    // Only someone who may ask the computer for things gets its jobs.
    onChange: host ? ask : null,
    dialog: change ? (
      <HostChangeDialog
        env={env}
        change={change}
        helperRuns={host?.helper.running ?? false}
        onClose={() => {
          setChange(null)
          void router.invalidate()
        }}
        onDone={() => void router.invalidate()}
      />
    ) : null,
  }
}
