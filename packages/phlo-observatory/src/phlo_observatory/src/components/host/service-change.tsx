/** Starts, stops or restarts a service from any page that shows one. */
import * as React from 'react'
import { StartChange } from '@/components/host/start-change'
import { stoppedNeedsOf, upWithout } from '@/lib/services'
import { are, listed } from '@/lib/words'
import type { Change } from '@/components/host/change-dialog'
import type { HostJobs } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'
import type { ServiceNow } from '@/lib/services'

export type ServiceChange = 'start' | 'stop' | 'restart'
/** `from` is the button, and the question stands under it. */
export type OnServiceChange = (
  what: ServiceChange,
  id: string,
  from: Element,
) => void
type Say = (id: string, all: Array<ServiceNow>) => Change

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
})

const says: Record<ServiceChange, Say> = { start, stop, restart }

/**
 * The question before a service changes, and how to ask it. The page keeps still
 * meanwhile, so that the button it stands under stays where it is.
 */
export function useServiceChange(
  env: Env,
  host: HostJobs | null,
  all: Array<ServiceNow>,
) {
  // As it was when someone asked: the list changes while the dialog is open.
  const [asked, setAsked] = React.useState<{
    change: Change
    from: Element
  } | null>(null)
  const ask: OnServiceChange = (what, id, from) =>
    setAsked({ change: says[what](id, all), from })
  return {
    asking: asked !== null,
    // Only someone who may ask the computer for things gets its jobs.
    onChange: host ? ask : null,
    question: asked ? (
      <StartChange
        env={env}
        {...asked}
        helperRuns={host?.helper.running ?? false}
        onClose={() => setAsked(null)}
      />
    ) : null,
  }
}
