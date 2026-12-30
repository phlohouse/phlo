/**
 * Server-function parsing cannot allocate an unbounded multipart or JSON body. Node runs this one
 * and not Bun: Observatory's server runs on Node, and the two build a Request differently.
 */
import assert from 'node:assert/strict'
import { describe, it, mock } from 'node:test'
import { withServerFunctionBodyLimit } from '../src/lib/request-body-limit.ts'

function streamed(chunks) {
  const body = new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk)
      controller.close()
    },
  })
  const init = {
    method: 'POST',
    body,
    duplex: 'half',
    headers: { 'content-type': 'multipart/form-data; boundary=test' },
  }
  return new Request('http://localhost/_serverFn/retain', init)
}
describe('server function body limits', () => {
  it('reads lazy framework metadata before locking the incoming stream', async () => {
    const original = streamed([new Uint8Array([97, 98, 99])])
    let metadataRead = false
    const lazyRequest = new Proxy(original, {
      get(target, property) {
        if (property === 'credentials') {
          const init = {
            method: target.method,
            body: target.body,
            duplex: 'half',
          }
          const native = new Request(target.url, init)
          metadataRead = true
          return native.credentials
        }
        return Reflect.get(target, property, target)
      },
    })
    const response = await withServerFunctionBodyLimit(
      lazyRequest,
      async (request) => new Response(await request.text()),
      3,
    )
    assert.equal(metadataRead, true)
    assert.equal(await response.text(), 'abc')
  })

  it('accepts framework request proxies and preserves request identity and cancellation', async () => {
    const cancellation = new AbortController()
    const original = new Request(
      'http://localhost/_serverFn/save?env=sandbox',
      {
        method: 'POST',
        body: '{"sql":"select 1"}',
        headers: {
          'content-type': 'application/json',
          authorization: 'Bearer test-token',
          cookie: 'session=test-session',
        },
        signal: cancellation.signal,
        credentials: 'include',
        redirect: 'manual',
        cache: 'no-store',
      },
    )
    const frameworkRequest = new Proxy(original, {
      get(target, property) {
        if (typeof property === 'symbol') return undefined
        return Reflect.get(target, property, target)
      },
    })
    assert.throws(() => new Request(frameworkRequest), TypeError)
    const response = await withServerFunctionBodyLimit(
      frameworkRequest,
      async (bounded) => {
        assert.equal(bounded.url, original.url)
        assert.equal(bounded.method, 'POST')
        assert.deepEqual([...bounded.headers], [...original.headers])
        assert.equal(bounded.credentials, 'include')
        assert.equal(bounded.redirect, 'manual')
        assert.equal(bounded.cache, 'no-store')
        assert.equal(await bounded.text(), '{"sql":"select 1"}')
        cancellation.abort()
        assert.equal(bounded.signal.aborted, true)
        return new Response('saved')
      },
    )
    assert.equal(await response.text(), 'saved')
  })

  it('rejects declared oversize requests before the parser runs', async () => {
    const parser = mock.fn()
    const response = await withServerFunctionBodyLimit(
      new Request('http://localhost/_serverFn/retain', {
        method: 'POST',
        headers: { 'content-length': '11' },
        body: '01234567890',
      }),
      parser,
      10,
    )
    assert.equal(response.status, 413)
    assert.equal(response.headers.get('cache-control'), 'private, no-store')
    assert.equal(parser.mock.callCount(), 0)
  })
  it('caps chunked requests without trusting content-length and converts parser errors to 413', async () => {
    const response = await withServerFunctionBodyLimit(
      streamed([new Uint8Array(6), new Uint8Array(6)]),
      async (request) => new Response(await request.arrayBuffer()),
      10,
    )
    assert.equal(response.status, 413)
    assert.equal(response.headers.get('cache-control'), 'private, no-store')
  })
  it('preserves permitted bytes and unrelated request paths', async () => {
    const response = await withServerFunctionBodyLimit(
      streamed([new Uint8Array([97, 98]), new Uint8Array([99])]),
      async (request) => new Response(await request.arrayBuffer()),
      3,
    )
    assert.equal(response.status, 200)
    assert.equal(await response.text(), 'abc')
    const unrelated = await withServerFunctionBodyLimit(
      new Request('http://localhost/other', { method: 'POST', body: 'larger' }),
      async (request) => new Response(await request.text()),
      3,
    )
    assert.equal(await unrelated.text(), 'larger')
  })
})
