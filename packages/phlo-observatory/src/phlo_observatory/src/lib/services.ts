/** Says how each service of the lakehouse is doing, from its health check and from its computer. */
import {
  environmentServices,
  serviceHealthLabel,
  serviceHealthTone,
} from './data/api/client'
import { sentence } from './words'
import type { MarkTone } from '@/components/ui/marks'
import type { ObservatoryServiceList } from './data/api/client'
import type { HostServices } from './data/api/host'

export type OnHost = HostServices['items'][number]
export type ServiceNow = {
  id: string
  mark: MarkTone
  says: string
  /** More about what is wrong. */
  detail: string | null
  about: string | null
  answers_in: number | null
  /** phlo runs it, so phlo can restart it. A cloud bucket is somebody else's. */
  ours: boolean
  /** Someone stopped it. */
  stopped: boolean
  /** What the computer sees of it, when it runs there. */
  host: OnHost | null
}

const words: Partial<Record<string, string>> = {
  healthy: 'Working',
  unhealthy: 'Not working',
  unavailable: 'Not answering',
  degraded: 'With problems',
  inactive: 'Not running',
  unknown: 'Not known',
  'not configured': 'No health check',
  'not bound': 'Not part of this environment',
  'stale observation': 'Not checked lately',
}
const tones = { ok: 'ok', warn: 'warn', bad: 'bad', neutral: 'none' } as const

/** One that runs again, before its check says so. */
const started = {
  ok: { mark: 'ok', says: 'Working' },
  warn: { mark: 'warn', says: 'Starting' },
  bad: { mark: 'bad', says: 'Not working' },
  off: { mark: 'none', says: 'Not running' },
} as const

/** What someone just stopped or started, which the checks see a little later. */
function justChanged(
  label: string,
  host: OnHost | null,
): Pick<ServiceNow, 'mark' | 'says' | 'stopped'> | null {
  if (host ? host.stopped : label === 'stopped')
    return { mark: 'none', says: 'Stopped', stopped: true }
  return host && (label === 'stopped' || label === 'inactive')
    ? { ...started[host.mark], stopped: false }
    : null
}

function checked(
  service: ObservatoryServiceList['items'][number],
  label: string,
  host: OnHost | null,
) {
  const tone = tones[serviceHealthTone(service)]
  const tight = tone !== 'bad' && host?.close_to_limit === true
  return {
    mark: tight ? 'warn' : tone,
    says: tight ? 'Low on memory' : (words[label] ?? sentence(label)),
    detail: service.detail
      ? sentence(service.detail)
      : tight
        ? 'It has used most of the memory it may use, and stops when it needs more.'
        : null,
    answers_in: service.response_time_seconds,
    stopped: false,
  } as const
}

export function servicesNow(
  services: ObservatoryServiceList['items'],
  seen: HostServices,
): Array<ServiceNow> {
  const onHost = new Map(seen.items.map((item) => [item.service, item]))
  return environmentServices(services).map((service) => {
    const host = onHost.get(service.id) ?? null
    const label = serviceHealthLabel(service)
    const changed = justChanged(label, host)
    return {
      id: service.id,
      about: host?.about ?? service.about ?? null,
      ours: host !== null || service.definition_state === 'configured',
      host,
      ...(changed
        ? { ...changed, detail: null, answers_in: null }
        : checked(service, label, host)),
    }
  })
}

/** All that `next` leads to from a service, without the service itself. */
function reached(id: string, next: (id: string) => Array<string>) {
  const found = new Set<string>()
  const waiting = next(id)
  for (const name of waiting)
    if (name !== id && !found.has(name)) {
      found.add(name)
      waiting.push(...next(name))
    }
  return found
}

/** The running services that cannot work without this one, also through another. */
export function upWithout(id: string, all: Array<ServiceNow>) {
  const users = reached(id, (name) =>
    all.flatMap((each) => (each.host?.needs.includes(name) ? each.id : [])),
  )
  return all.flatMap((each) =>
    users.has(each.id) && each.host?.running ? each.id : [],
  )
}

/** The stopped services that this one needs, also through another. */
export function stoppedNeedsOf(id: string, all: Array<ServiceNow>) {
  const known = new Map(all.map((each) => [each.id, each]))
  const needs = reached(id, (name) => [...(known.get(name)?.host?.needs ?? [])])
  return all.flatMap((each) =>
    needs.has(each.id) && each.stopped ? each.id : [],
  )
}

/** Those that need someone, the worst first. */
export const troubled = (services: Array<ServiceNow>) => [
  ...services.filter(({ mark }) => mark === 'bad'),
  ...services.filter(({ mark }) => mark === 'warn'),
]

/** How much of its memory it uses, from 0 to 100. */
export const memoryShare = (host: OnHost | null) =>
  host?.memory_bytes && host.memory_limit_bytes
    ? Math.round((100 * host.memory_bytes) / host.memory_limit_bytes)
    : null
