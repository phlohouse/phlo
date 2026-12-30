/** What the pages of packages can ask of the API: what their package says, and nothing else. */
import { afterEach, expect, it, vi } from 'vitest'
import { PhloApiError } from './client'
import { pathOfPackages, proxyExtensionApi } from './extensions'
import type * as ClientApi from './client'

const phloApi = vi.hoisted(() => vi.fn())
vi.mock('./client', async (original) => ({
  ...(await original<typeof ClientApi>()),
  phloApi,
}))
// The handlers of the server, run here as they are.
vi.mock('@tanstack/react-start', () => ({
  createServerOnlyFn: (fn: unknown) => fn,
  createServerFn: () => {
    const chain = {
      validator: (_schema: unknown) => chain,
      handler: (handler: unknown) => handler,
    }
    return chain
  },
}))
afterEach(() => vi.resetAllMocks())

const extension = (enabled: boolean) => ({
  name: 'orchard',
  enabled,
  manifest: { ui: { api: ['/api/v1/trees'] } },
})
/** The API lists the package first, and then says this. */
function api(enabled: boolean, answer?: () => unknown) {
  phloApi.mockImplementation((path: string) =>
    path === '/api/v1/extensions'
      ? Promise.resolve({ items: [extension(enabled)] })
      : new Promise((resolve) => resolve(answer?.())),
  )
}

it.each([
  ['/api/v1/trees', 'trees'],
  ['/api/v1/trees/oak%20tree?env=dev', 'trees/oak%20tree?env=dev'],
  ['/api/v1/trees-old', null],
  ['/api/v1/secrets', null],
  ['/api/v1/trees/../secrets', null],
  ['/api/v1/trees/%2e%2e/secrets', null],
])('of %s it passes on %s', async (asked, passed) => {
  api(true)
  expect(await pathOfPackages(asked)).toBe(passed)
})

it('passes on nothing for a package that is switched off', async () => {
  api(false)
  expect(await pathOfPackages('/api/v1/trees')).toBeNull()
})

const ask = () =>
  proxyExtensionApi({
    data: { path: '/api/v1/trees', method: 'PUT', body: '{"name":"oak"}' },
  })

it('sends the change, and hands back what the API says', async () => {
  api(true, () => ({ id: 1 }))
  expect(await ask()).toEqual({ ok: true, status: 200, text: '{"id":1}' })
  expect(phloApi).toHaveBeenLastCalledWith(
    '/api/v1/trees',
    expect.anything(),
    expect.objectContaining({ method: 'PUT', body: { name: 'oak' } }),
  )
})

it('hands back a refusal to put right, and throws other errors', async () => {
  api(true, () => {
    throw new PhloApiError(409, 'There is an oak already.')
  })
  expect(await ask()).toEqual({
    ok: false,
    status: 409,
    text: 'There is an oak already.',
  })
  api(true, () => {
    throw new PhloApiError(500, 'It broke.')
  })
  await expect(ask()).rejects.toThrow()
})
