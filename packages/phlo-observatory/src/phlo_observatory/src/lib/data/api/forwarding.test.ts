/** Exercises the Node transport against a real HTTP boundary with request-scoped identity. */
import { createServer } from 'node:http'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { z } from 'zod'
import {
  aboutThePage,
  bearerOf,
  orSignIn,
  parseApiResponse,
  phloApi,
  servicesSchema,
} from './client'

const requestHeaders = vi.hoisted(() => new Map<string, string>())
vi.mock('@tanstack/react-start', () => ({
  createServerOnlyFn: (fn: unknown) => fn,
}))
vi.mock('@tanstack/react-start/server', () => ({
  getRequestHeader: (name: string) => requestHeaders.get(name),
}))
afterEach(() => {
  requestHeaders.clear()
  vi.unstubAllEnvs()
})

describe('where the page is open', () => {
  it('passes on what the browser said, and that something stands in between', () => {
    requestHeaders.set('host', 'localhost:3001')
    requestHeaders.set('phlo-page-host', 'made-up')
    expect(aboutThePage()).toEqual({ 'phlo-page-host': 'localhost:3001' })
    requestHeaders.set('origin', 'http://localhost:3001')
    requestHeaders.set('x-forwarded-for', '192.168.1.20')
    expect(aboutThePage()).toEqual({
      'phlo-page-host': 'localhost:3001',
      'phlo-page-origin': 'http://localhost:3001',
      'phlo-page-passed-on': 'x-forwarded-for',
    })
  })
})

describe('a lakehouse that is shared through a private network', () => {
  const asks = (headers: Record<string, string>) =>
    bearerOf((name) => headers[name])

  it('shows the API who asks by the cookie of its sign-in', () => {
    const cookie =
      'theme=dark; __Host-phlo-session=aa.b-b.c_c; phlo-role=viewer'
    expect(asks({ cookie })).toBe('Bearer aa.b-b.c_c')
    expect(asks({ cookie, authorization: 'Bearer own' })).toBe('Bearer own')
    for (const other of [
      'x__Host-phlo-session=aa.bb.cc',
      '__Host-phlo-session=aa.bb.cc\u0020dd',
      '__Host-phlo-session=not-a-token',
    ])
      expect(asks({ cookie: other })).toBeUndefined()
  })

  it('says where someone who is not signed in has to go', async () => {
    const refused = (status: number, headers: Record<string, string>) =>
      orSignIn(
        parseApiResponse({
          response: new Response('{}', { status, headers }),
          schema: z.unknown(),
        }),
      )
    const at = 'https://shop.example.ts.net/phlo-sign-in'
    expect(await refused(401, { 'phlo-sign-in': at })).toEqual({
      signInAt: at,
      answers: null,
    })
    await expect(refused(401, {})).rejects.toThrow('Sign in to access Phlo')
    await expect(refused(403, { 'phlo-sign-in': at })).rejects.toThrow(
      'permission',
    )
    expect(await orSignIn(Promise.resolve(7))).toEqual({
      signInAt: null,
      answers: 7,
    })
  })
})

describe('authenticated Node forwarding', () => {
  it('uses each caller identity and exact mutation intent, never a configured shared token', async () => {
    const received: Array<{
      authorization?: string
      path?: string
      method?: string
      body: string
    }> = []
    const server = createServer(async (req, res) => {
      let body = ''
      for await (const chunk of req) body += chunk
      received.push({
        authorization: req.headers.authorization,
        path: req.url,
        method: req.method,
        body,
      })
      res.setHeader('content-type', 'application/json')
      res.end(JSON.stringify({ env: 'staging', accepted: true }))
    })
    await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve))
    const address = server.address()
    if (!address || typeof address === 'string')
      throw new Error('No HTTP listener')
    vi.stubEnv('PHLO_API_URL', `http://127.0.0.1:${address.port}`)
    vi.stubEnv('PHLO_API_TOKEN', 'shared-token-must-not-be-used')
    const schema = z.object({
      env: z.literal('staging'),
      accepted: z.boolean(),
    })
    try {
      requestHeaders.set('authorization', 'Bearer alice')
      requestHeaders.set('x-auth-request-access-token', 'proxy-token')
      await expect(
        phloApi('/api/v1/queries?env=staging', schema, {
          env: 'staging',
          method: 'POST',
          body: { sql: 'SELECT 7' },
          idempotencyKey: 'once',
        }),
      ).resolves.toEqual({ env: 'staging', accepted: true })
      requestHeaders.delete('authorization')
      await phloApi('/api/v1/services?env=staging', schema, { env: 'staging' })
      requestHeaders.clear()
      await phloApi('/api/v1/services?env=staging', schema)
      expect(received).toEqual([
        {
          authorization: 'Bearer alice',
          path: '/api/v1/queries?env=staging',
          method: 'POST',
          body: '{"sql":"SELECT 7"}',
        },
        {
          authorization: 'Bearer proxy-token',
          path: '/api/v1/services?env=staging',
          method: 'GET',
          body: '',
        },
        {
          authorization: undefined,
          path: '/api/v1/services?env=staging',
          method: 'GET',
          body: '',
        },
      ])
    } finally {
      await new Promise<void>((resolve, reject) =>
        server.close((err) => (err ? reject(err) : resolve())),
      )
    }
  })

  it('preserves permission/backend failures and rejects cross-environment payloads at the actual transport', async () => {
    vi.stubEnv('PHLO_API_URL', 'http://api.invalid')
    const fetch = vi.spyOn(globalThis, 'fetch')
    try {
      for (const status of [401, 403, 503]) {
        fetch.mockResolvedValueOnce(
          Response.json({ detail: 'private' }, { status }),
        )
        await expect(
          phloApi('api/v1/services?env=staging', servicesSchema, {
            env: 'staging',
          }),
        ).rejects.toMatchObject({ status, name: 'PhloApiError' })
      }
      fetch.mockResolvedValueOnce(Response.json({ env: 'prod' }))
      await expect(
        phloApi('api/v1/services?env=staging', z.object({ env: z.string() }), {
          env: 'staging',
        }),
      ).rejects.toThrow('different environment')
      fetch.mockRejectedValueOnce(new Error('private network detail'))
      await expect(phloApi('api/v1/services', servicesSchema)).rejects.toThrow(
        'Phlo API is unreachable.',
      )
      const slow = () =>
        fetch.mockRejectedValueOnce(new DOMException('slow', 'TimeoutError'))
      slow()
      await expect(phloApi('api/v1/services', servicesSchema)).rejects.toThrow(
        'Phlo API did not answer within 10 seconds. Try again.',
      )
      slow()
      await expect(
        phloApi('api/v1/change', servicesSchema, {
          method: 'POST',
          body: {},
          timeoutMs: 60_000,
        }),
      ).rejects.toThrow('within 60 seconds. It may still be working')
    } finally {
      fetch.mockRestore()
    }
  })
})
