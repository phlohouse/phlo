/** The line to one terminal: hears what it says from any point on, and types in order. */
import { z } from 'zod'
import { PASS_HEADER } from '@/lib/terminal-pass'

export type Size = { columns: number; rows: number }

const headers = { [PASS_HEADER]: '1', 'content-type': 'application/json' }
const openedSchema = z.object({ id: z.string(), opened_at: z.string() })
const refusedSchema = z.object({ error: z.object({ message: z.string() }) })
const pause = (ms: number) =>
  new Promise((resolve) => window.setTimeout(resolve, ms))
// Longer pastes go in parts.
const AT_ONCE = 32 * 1024

/** Someone who is signed out gets a sign-in page, or is sent to one. */
const isSignedOut = (answer: Response) =>
  answer.status === 401 ||
  answer.type === 'opaqueredirect' ||
  (answer.status < 500 &&
    Boolean(answer.headers.get('content-type')?.startsWith('text/html')))

async function refusal(answer: Response) {
  if (isSignedOut(answer))
    return 'You are signed out. Sign in again in another tab, and it goes on here.'
  const text = await answer.text()
  try {
    return refusedSchema.parse(JSON.parse(text)).error.message
  } catch {
    return text || `Phlo API request failed (${answer.status}).`
  }
}

/** It was refused, and may be allowed again later. The message is for a person. */
class Refused extends Error {}

/** Asks for one terminal. Fails where asking again may help. */
async function ask(id: string, init: RequestInit, query = '') {
  const answer = await fetch(`/io/terminals/${id}${query}`, {
    ...init,
    headers,
    redirect: 'manual',
  })
  if (isSignedOut(answer) || answer.status === 403)
    throw new Refused(await refusal(answer))
  if (answer.status >= 500) throw new Error('unreachable')
  return answer
}

/** Opens a new terminal. Fails with the reason in words. */
export async function openTerminal(size: Size) {
  const answer = await fetch('/io/terminals', {
    method: 'POST',
    headers,
    body: JSON.stringify(size),
    redirect: 'manual',
  })
  if (!answer.ok || isSignedOut(answer)) throw new Error(await refusal(answer))
  return openedSchema.parse(await answer.json())
}

export async function closeTerminal(id: string) {
  await fetch(`/io/terminals/${id}`, { method: 'DELETE', headers })
}

type Hears = {
  /** What it says. `old` is what it said before this page listened. */
  words: (content: Uint8Array, old: boolean) => void
  /** Words are missing here, so the screen starts again. */
  gap: () => void
  up: () => void
  /** The line is down, and is tried again. With a reason where one was given. */
  down: (reason: string | null) => void
  /** It has ended. With a reason where the shell did not end by itself. */
  ended: (reason: string | null) => void
}

export class TerminalLine {
  private readonly stopped = new AbortController()
  private at = 0
  // Where the words began that this page is the first to hear.
  private joinedAt: number | undefined
  private typed = ''
  private size: Size | undefined
  private sending = false
  // How often in a row typing failed. The line coming up again starts it anew.
  private misses = 0

  constructor(
    private readonly id: string,
    private readonly hears: Hears,
  ) {
    void this.listen()
  }

  type(text: string) {
    this.typed += text
    void this.send()
  }

  resize(size: Size) {
    this.size = size
    void this.send()
  }

  hangUp() {
    this.stopped.abort()
  }

  private get over() {
    return this.stopped.signal.aborted
  }

  private async listen() {
    let failures = 0
    while (!this.over) {
      try {
        const answer = await ask(
          this.id,
          { signal: this.stopped.signal },
          `?start=${this.at}`,
        )
        if (answer.status === 204)
          return this.hears.ended(answer.headers.get('phlo-terminal-said'))
        if (!answer.ok || !answer.body)
          return this.hears.ended(await refusal(answer))
        failures = 0
        this.hears.up()
        this.misses = 0
        void this.send()
        await this.hear(answer, answer.body)
      } catch (error) {
        if (this.over) return
        failures += 1
        this.isDown(error)
        await pause(Math.min(500 * failures, 5000))
      }
    }
  }

  private isDown(error: unknown) {
    this.hears.down(error instanceof Refused ? error.message : null)
  }

  private async hear(answer: Response, body: ReadableStream<Uint8Array>) {
    const start = Number(answer.headers.get('phlo-terminal-start'))
    this.joinedAt ??= Number(answer.headers.get('phlo-terminal-now'))
    if (start !== this.at) this.hears.gap()
    this.at = start
    const reader = body.getReader()
    for (;;) {
      const { done, value } = await reader.read()
      if (done || this.over) return
      // One piece can hold both what was said before and what is new.
      const old = Math.max(0, this.joinedAt - this.at)
      this.at += value.byteLength
      for (const isOld of [true, false]) {
        const words = isOld ? value.subarray(0, old) : value.subarray(old)
        if (words.byteLength) this.hears.words(words, isOld)
      }
    }
  }

  /** One request at a time, so that letters arrive in the order they were typed. */
  private async send() {
    if (this.sending) return
    this.sending = true
    this.misses = 0
    let refused = false
    while ((this.typed || this.size) && !this.over && this.misses < 5) {
      const typed = this.typed.slice(0, AT_ONCE)
      const size = this.size
      try {
        await ask(this.id, {
          method: 'POST',
          body: JSON.stringify({ typed: typed || undefined, size }),
        })
        this.typed = this.typed.slice(typed.length)
        if (this.size === size) this.size = undefined
        this.misses = 0
        if (refused) this.hears.up()
        refused = false
      } catch (error) {
        if (this.over) return
        this.misses += 1
        refused = error instanceof Refused
        if (refused) this.isDown(error)
        await pause(300 * this.misses)
      }
    }
    this.sending = false
  }
}
