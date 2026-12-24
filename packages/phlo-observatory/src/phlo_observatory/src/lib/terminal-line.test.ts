/** A line to a terminal misses nothing, says nothing twice, and types in order. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { TerminalLine } from '@/lib/terminal-line'

type Answer = () => Response | Promise<Response>
let answers: Array<Answer>
let heard: Array<string>
let typed: Array<unknown>
let typing: Array<Answer>
let starts: Array<string | null>
const lines: Array<TerminalLine> = []

const says =
  (text: string, start: number, now = start + text.length) =>
  () =>
    new Response(text, {
      headers: {
        'phlo-terminal-start': String(start),
        'phlo-terminal-now': String(now),
      },
    })
const ended = (said?: string) => () =>
  new Response(null, {
    status: 204,
    headers: said ? { 'phlo-terminal-said': said } : {},
  })

function line() {
  const one = new TerminalLine('abc', {
    words: (content, old) =>
      heard.push(`${old ? 'old' : 'new'} ${new TextDecoder().decode(content)}`),
    gap: () => heard.push('gap'),
    up: () => heard.push('up'),
    down: (reason) => heard.push(reason ? `down ${reason}` : 'down'),
    ended: (reason) => heard.push(`ended ${reason}`),
  })
  lines.push(one)
  return one
}
const over = () =>
  vi.waitFor(() => expect(heard.at(-1)).toMatch(/^ended/), { timeout: 3000 })

beforeEach(() => {
  answers = []
  heard = []
  typed = []
  typing = []
  starts = []
  vi.stubGlobal('window', { setTimeout: (run: () => void) => setTimeout(run) })
  vi.stubGlobal('fetch', async (where: string, init: RequestInit) => {
    if (init.method === 'POST') {
      typed.push(JSON.parse(String(init.body)))
      await new Promise((resolve) => setTimeout(resolve, 5))
      return (typing.shift() ?? ended())()
    }
    starts.push(new URL(where, 'http://x').searchParams.get('start'))
    return (answers.shift() ?? ended())()
  })
})
afterEach(() => {
  for (const one of lines.splice(0)) one.hangUp()
  vi.unstubAllGlobals()
})

describe('the line to a terminal', () => {
  it('goes on where it was, and knows what was said before', async () => {
    answers = [says('hello', 0), says(' you', 5)]
    line()
    await over()
    expect(starts).toEqual(['0', '5', '9'])
    expect(heard).toEqual(['up', 'old hello', 'up', 'new  you', 'ended null'])
  })

  it('starts the screen again where words are missing', async () => {
    answers = [says('hello', 0), says('later', 100)]
    line()
    await over()
    expect(heard).toContain('gap')
    expect(starts.at(-1)).toBe('105')
  })

  it('tries again when the line is down, and says why a terminal ended', async () => {
    answers = [
      () => Promise.reject(new TypeError('fetch failed')),
      () =>
        new Response('<p>Bad gateway</p>', {
          status: 502,
          headers: { 'content-type': 'text/html' },
        }),
      says('hello', 0),
      ended('Terminals were turned off.'),
    ]
    line()
    await over()
    expect(heard).toEqual([
      'down',
      'down',
      'up',
      'old hello',
      'ended Terminals were turned off.',
    ])
  })

  it('takes the reason from a refusal', async () => {
    answers = [
      () =>
        Response.json(
          { error: { message: 'There is no such terminal.' } },
          { status: 404 },
        ),
    ]
    line()
    await over()
    expect(heard).toEqual(['ended There is no such terminal.'])
  })

  it('tells old words from new ones that come in the same piece', async () => {
    answers = [says('hello you', 0, 5)]
    line()
    await over()
    expect(heard).toEqual(['up', 'old hello', 'new  you', 'ended null'])
  })

  it('shows no sign-in page, says who is signed out, and goes on after', async () => {
    answers = [
      () =>
        new Response('<p>Sign in</p>', {
          headers: { 'content-type': 'text/html' },
        }),
      () => new Response(null, { status: 401 }),
      says('hello', 0),
    ]
    line()
    await over()
    const signedOut = expect.stringMatching(/^down You are signed out/)
    expect(heard).toEqual([
      signedOut,
      signedOut,
      'up',
      'old hello',
      'ended null',
    ])
  })

  it('keeps what was typed while it is refused, and says why', async () => {
    answers = [() => new Promise<Response>(() => undefined)]
    typing = [
      () =>
        Response.json(
          { error: { message: 'Only admins open terminals.' } },
          { status: 403 },
        ),
    ]
    line().type('ls')
    await vi.waitFor(() => expect(heard).toHaveLength(2))
    expect(typed).toEqual([{ typed: 'ls' }, { typed: 'ls' }])
    expect(heard).toEqual(['down Only admins open terminals.', 'up'])
  })

  it('types what it kept when the line comes up during the last try', async () => {
    let comeUp: (answer: Response) => void = () => undefined
    answers = [
      () => new Promise<Response>((resolve) => (comeUp = resolve)),
      () => new Promise<Response>(() => undefined),
    ]
    const down = () => new Response(null, { status: 502 })
    typing = [
      down,
      down,
      down,
      down,
      async () => {
        comeUp(says('hello', 0)())
        await vi.waitFor(() => expect(heard).toContain('old hello'))
        return down()
      },
    ]
    line().type('ls')
    await vi.waitFor(() => expect(typed).toHaveLength(6))
  })

  it('types one request at a time, in order, with the newest size', async () => {
    answers = [() => new Promise<Response>(() => undefined)]
    const one = line()
    one.type('a')
    one.type('b')
    one.resize({ columns: 80, rows: 20 })
    one.resize({ columns: 90, rows: 20 })
    one.type('c')
    await vi.waitFor(() => expect(typed).toHaveLength(2))
    expect(typed).toEqual([
      { typed: 'a' },
      { typed: 'bc', size: { columns: 90, rows: 20 } },
    ])
  })
})
