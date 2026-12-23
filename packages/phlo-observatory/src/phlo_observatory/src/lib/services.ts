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

export function servicesNow(
  services: ObservatoryServiceList['items'],
  seen: HostServices,
): Array<ServiceNow> {
  const onHost = new Map(seen.items.map((item) => [item.service, item]))
  return environmentServices(services).map((service) => {
    const host = onHost.get(service.id) ?? null
    const tone = tones[serviceHealthTone(service)]
    const label = serviceHealthLabel(service)
    const tight = tone !== 'bad' && host?.close_to_limit === true
    return {
      id: service.id,
      mark: tight ? 'warn' : tone,
      says: tight ? 'Low on memory' : (words[label] ?? sentence(label)),
      detail: service.detail
        ? sentence(service.detail)
        : tight
          ? 'It has used most of the memory it may use, and stops when it needs more.'
          : null,
      about: host?.about ?? service.about ?? null,
      answers_in: service.response_time_seconds,
      ours: host !== null || service.definition_state === 'configured',
      host,
    }
  })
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
