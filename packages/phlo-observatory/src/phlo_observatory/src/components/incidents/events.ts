/** What the things that happen to an incident are called. */
import { sentence } from '@/lib/words'

const names: Record<string, string> = {
  signal: 'Noticed',
  comment: 'Comment',
  updated: 'Changed',
  resolution_comment: 'Resolved',
  schema_decision: 'Columns decided',
  query_evidence: 'Query kept with it',
  subscription: 'Followed',
  effect_delivery: 'phlo told people or paused schedules',
  follow_up_created: 'Added to what is left to do',
  follow_up_updated: 'Changed in what is left to do',
}

/** The name of a kind of event, for someone who has not seen what it holds. */
export const eventName = (kind: string) =>
  names[kind] ?? sentence(kind.replaceAll('_', ' '))

/** How what phlo was asked to do went. */
export const deliveries = {
  notification: {
    delivered: 'People were told',
    failed: 'Nobody could be told',
    waits: 'phlo is telling people',
  },
  pause: {
    delivered: 'The schedules of the tables that use it are paused',
    failed: 'The schedules of the tables that use it could not be paused',
    waits: 'phlo is pausing the schedules of the tables that use it',
  },
}

const said = (value: unknown) => (typeof value === 'string' ? value : undefined)

function delivery(payload: Record<string, unknown>) {
  const { effect, status } = payload
  if (effect !== 'notification' && effect !== 'pause') return undefined
  if (status !== 'delivered' && status !== 'failed') return undefined
  return { title: deliveries[effect][status], more: said(payload.error) }
}

/** An event in words, or only its name when what it holds has to be shown. */
export function eventWords(
  kind: string,
  payload: Record<string, unknown>,
): { title: string; more?: string; told: boolean } {
  const sent = kind === 'effect_delivery' ? delivery(payload) : undefined
  if (sent) return { ...sent, told: true }
  if (kind === 'subscription')
    return {
      title: payload.subscribed ? 'Follows it now' : 'Follows it no more',
      told: true,
    }
  return { title: eventName(kind), told: false }
}
