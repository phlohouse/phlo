/** What the browser sends to a terminal, and what the API hears of it. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { PASS_HEADER, passToTerminals } from '@/lib/terminal-pass'

const asked = vi.fn<typeof fetch>()
const ask = (headers: Record<string, string>, init: RequestInit = {}) =>
  passToTerminals(
    new Request('http://localhost:3001/io/terminals', { ...init, headers }),
    '',
  )

beforeEach(() => {
  asked.mockReset()
  vi.stubGlobal('fetch', asked)
  vi.stubEnv('PHLO_API_URL', 'http://phlo-api:4000')
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.unstubAllEnvs()
})

describe('passing words to a terminal', () => {
  it('refuses what another website can send without asking', async () => {
    const answer = await ask({}, { method: 'POST', body: '{}' })
    expect(answer.status).toBe(403)
    expect(asked).not.toHaveBeenCalled()
  })

  it('tells the API who asks and at which address, and passes the answer on', async () => {
    asked.mockResolvedValue(
      new Response('hello', {
        headers: { 'phlo-terminal-start': '7', 'set-cookie': 'a=b' },
      }),
    )
    const answer = await ask(
      { [PASS_HEADER]: '1', authorization: 'Bearer me', host: 'nas:3001' },
      { method: 'POST', body: '{"typed":"ls"}' },
    )
    const [url, init] = asked.mock.calls[0]
    expect(String(url)).toBe('http://phlo-api:4000/api/v1/host-terminals')
    expect(init).toMatchObject({
      method: 'POST',
      body: '{"typed":"ls"}',
    })
    const sent = new Headers(init?.headers)
    expect(sent.get('authorization')).toBe('Bearer me')
    expect(sent.get('phlo-page-host')).toBe('nas:3001')
    expect(await answer.text()).toBe('hello')
    expect(answer.headers.get('phlo-terminal-start')).toBe('7')
    expect(answer.headers.get('set-cookie')).toBeNull()
  })

  it('says when the API is not there', async () => {
    asked.mockRejectedValue(new TypeError('fetch failed'))
    expect((await ask({ [PASS_HEADER]: '1' })).status).toBe(502)
  })
})
