/** The web pages that other tools of the lakehouse have, and where this browser finds them. */
import * as React from 'react'
import { environmentServices } from './data/api/client'
import type { ObservatoryServiceList } from './data/api/client'

type Service = ObservatoryServiceList['items'][number]
type ServicePage = NonNullable<Service['page']>
type Here = { hostname: string; protocol: string }

export type WebPage = {
  service: string
  title: string
  /** Where this browser finds it, or null when it cannot. */
  address: string | null
  /** Why it does not open now, or null when it does. */
  shut: 'stopped' | 'down' | 'starting' | 'elsewhere' | null
  /** Whether a page here can show it. */
  inside: boolean
  first: string | null
  password: string | null
}

/** The names and addresses that always mean the computer that uses them. */
const isThisComputer = (hostname: string) =>
  /^(localhost|.+\.localhost|127(\.\d+){3}|\[::1\])$/.test(hostname)

function addressOf(page: ServicePage, { hostname }: Here) {
  if (page.public_url) return page.public_url
  // Not every browser knows such names, so only one that came by a name gets them.
  if (page.named && hostname.endsWith('.localhost'))
    return `${page.named}${page.path}`
  if (isThisComputer(hostname))
    return `${page.scheme}://localhost:${page.port}${page.path}`
  return page.open_to_others
    ? `${page.scheme}://${hostname}:${page.port}${page.path}`
    : null
}

const downNow = new Set<Service['status']>([
  'unhealthy',
  'unavailable',
  'inactive',
])

function shutBy(service: Service, address: string | null): WebPage['shut'] {
  if (service.reason === 'stopped') return 'stopped'
  if (service.runtime_state === 'starting') return 'starting'
  if (service.runtime_state === 'stopped' || downNow.has(service.status))
    return 'down'
  return address === null ? 'elsewhere' : null
}

/** A page that came safely does not show one that did not, except from this computer. */
const mayShow = (address: string, { protocol }: Here) =>
  protocol !== 'https:' ||
  address.startsWith('https:') ||
  isThisComputer(new URL(address).hostname)

export const webPages = (
  services: ObservatoryServiceList['items'],
  here: Here,
): Array<WebPage> =>
  environmentServices(services)
    .flatMap((service): Array<WebPage> => {
      const { page } = service
      if (!page) return []
      const address = addressOf(page, here)
      return [
        {
          service: service.id,
          title: page.title,
          address,
          shut: shutBy(service, address),
          inside: page.inside && address !== null && mayShow(address, here),
          first: page.first,
          password: page.password,
        },
      ]
    })
    .toSorted((a, b) => a.title.localeCompare(b.title))

/** Why it does not open, in words. */
export const shutWords = ({ title, shut }: WebPage) =>
  shut === 'stopped'
    ? `Someone stopped ${title}.`
    : shut === 'down'
      ? `${title} is not working now.`
      : shut === 'starting'
        ? `${title} is still starting.`
        : shut === 'elsewhere'
          ? `${title} opens only on the computer that the lakehouse runs on.`
          : null

const never = () => () => {}

/** None until the browser says where it is, which the server does not know. */
export function useWebPages(
  services: ObservatoryServiceList['items'] | null,
): Array<WebPage> {
  const inBrowser = React.useSyncExternalStore(
    never,
    () => true,
    () => false,
  )
  return React.useMemo(
    () => (inBrowser && services ? webPages(services, window.location) : []),
    [inBrowser, services],
  )
}
