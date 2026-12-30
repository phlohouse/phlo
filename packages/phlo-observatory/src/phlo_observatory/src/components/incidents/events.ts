/** What the things that happen to an incident are called. */
import { formatJobLabel } from '@/lib/utils'
import { quotedName } from '@/components/jobs/job-name'
import { listed, sentence } from '@/lib/words'
import type { NameOfJob } from '@/components/jobs/job-name'

const names: Record<string, string> = {
  signal: 'Noticed',
  comment: 'Comment',
  updated: 'Changed',
  resolution_comment: 'Resolved',
  schema_decision: 'Columns decided',
  query_evidence: 'Query kept with it',
  subscription: 'Followed',
  effect_delivery: 'phlo told people, or paused or started schedules',
  follow_up_created: 'Added to what is left to do',
  follow_up_updated: 'Changed in what is left to do',
}

/** The name of a kind of event, for someone who has not seen what it holds. */
export const eventName = (kind: string) =>
  names[kind] ?? sentence(kind.replaceAll('_', ' '))

const deliveries = {
  notification: {
    delivered: 'People were told',
    failed: 'Nobody could be told',
    waits: 'phlo is telling people',
  },
  pause: {
    failed: 'The schedules of the tables that use it could not be paused',
    waits: 'phlo is pausing the schedules of the tables that use it',
  },
  resume: {
    failed: 'Not every schedule that it paused could be started again',
    waits: 'phlo is starting the schedules that it paused',
  },
}

const paused = (schedules: Array<string>, nameOf: NameOfJob) =>
  schedules.length
    ? `Paused: ${listed(schedules.map((id) => quotedName(nameOf(id))))}`
    : 'There was nothing to pause: no gold table with a schedule is built from it'

const started = (schedules: Array<string>, nameOf: NameOfJob) =>
  schedules.length
    ? `Started again: ${listed(schedules.map((id) => quotedName(nameOf(id))))}`
    : 'No schedule was started: each one ran already, or another incident keeps it paused'

/** How something went that phlo was asked to do, with the schedules that it is about. */
export function deliveryWords(
  kind: keyof typeof deliveries,
  status: string,
  schedules: Array<string>,
  nameOf: NameOfJob = formatJobLabel,
) {
  if (status !== 'delivered' && status !== 'failed')
    return deliveries[kind].waits
  if (status === 'failed') return deliveries[kind].failed
  if (kind === 'notification') return deliveries.notification.delivered
  return kind === 'pause'
    ? paused(schedules, nameOf)
    : started(schedules, nameOf)
}

function delivery(
  { effect, status, schedules, error }: Record<string, unknown>,
  nameOf?: NameOfJob,
) {
  if (effect !== 'notification' && effect !== 'pause' && effect !== 'resume')
    return undefined
  return {
    title: deliveryWords(
      effect,
      String(status),
      Array.isArray(schedules) ? schedules.map(String) : [],
      nameOf,
    ),
    more: typeof error === 'string' ? error : undefined,
  }
}

/** An event in words, or only its name when what it holds has to be shown. */
export function eventWords(
  kind: string,
  payload: Record<string, unknown>,
  nameOf?: NameOfJob,
): { title: string; more?: string; told: boolean } {
  const sent =
    kind === 'effect_delivery' ? delivery(payload, nameOf) : undefined
  if (sent) return { ...sent, told: true }
  if (kind === 'subscription')
    return {
      title: payload.subscribed ? 'Follows it now' : 'Follows it no more',
      told: true,
    }
  return { title: eventName(kind), told: false }
}
