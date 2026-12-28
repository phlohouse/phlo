/** Another tool's link has to work in the browser that shows it, or not be there. */
import { expect, it } from 'vitest'
import { shutWords, webPages } from './web-pages'
import type { ObservatoryServiceList } from './data/api/client'

type Service = ObservatoryServiceList['items'][number]
type Page = NonNullable<Service['page']>

const service = (page: Partial<Page> = {}, rest: Partial<Service> = {}) =>
  ({
    id: 'charts',
    status: 'healthy',
    observed_at: null,
    response_time_seconds: null,
    runtime_state: 'running',
    page: {
      title: 'Charts',
      port: 10007,
      path: '/ui/',
      scheme: 'http',
      open_to_others: false,
      named: 'http://charts.phlo.localhost',
      public_url: null,
      first: null,
      password: null,
      inside: true,
      ...page,
    },
    ...rest,
  }) satisfies Service

const here = { hostname: 'localhost', protocol: 'http:' }
const open = (one: Service, at = here) => webPages([one], at)[0]

it.each(['localhost', '127.0.0.1', '[::1]'])(
  'opens on the computer itself, as %s',
  (hostname) => {
    expect(open(service(), { ...here, hostname })).toMatchObject({
      address: 'http://localhost:10007/ui/',
      shut: null,
      inside: true,
    })
  },
)

it('opens by name for someone who came by name', () => {
  const byName = { ...here, hostname: 'observatory.phlo.localhost' }
  expect(open(service(), byName).address).toBe(
    'http://charts.phlo.localhost/ui/',
  )
  expect(open(service({ named: null }), byName).address).toBe(
    'http://localhost:10007/ui/',
  )
})

it('opens elsewhere only when others can reach its port', () => {
  const there = { hostname: 'shop.example', protocol: 'http:' }
  const shut = open(service(), there)
  expect(shut).toMatchObject({
    address: null,
    shut: 'elsewhere',
    inside: false,
  })
  expect(shutWords(shut)).toBe(
    'Charts opens only on the computer that the lakehouse runs on.',
  )
  expect(open(service({ open_to_others: true }), there).address).toBe(
    'http://shop.example:10007/ui/',
  )
  const own = service({ public_url: 'https://charts.shop.example' })
  expect(open(own, there).address).toBe('https://charts.shop.example')
})

it('does not show an unsafe page inside a safe one', () => {
  const there = { hostname: 'shop.example', protocol: 'https:' }
  const one = open(service({ open_to_others: true }), there)
  expect(one).toMatchObject({ shut: null, inside: false })
  const own = service({ public_url: 'https://charts.shop.example' })
  expect(open(own, there).inside).toBe(true)
  expect(open(service(), { ...here, protocol: 'https:' }).inside).toBe(true)
})

it.each([
  [{ reason: 'stopped', runtime_state: 'stopped' }, 'stopped'],
  [{ runtime_state: 'starting' }, 'starting'],
  [{ status: 'unhealthy' }, 'down'],
  [{ status: 'unknown', runtime_state: 'stopped' }, 'down'],
  // It runs, and nothing says whether it answers.
  [{ status: 'unknown' }, null],
] as const)('says why it does not open: %o', (rest, shut) => {
  expect(open(service({}, rest)).shut).toBe(shut)
})

it('lists what has a page, by title', () => {
  const list = [
    service({ title: 'Trino' }, { id: 'trino' }),
    service({}, { id: 'database', page: null }),
    service({ title: 'Dagster' }, { id: 'dagster' }),
  ]
  expect(webPages(list, here).map(({ title }) => title)).toEqual([
    'Dagster',
    'Trino',
  ])
})
