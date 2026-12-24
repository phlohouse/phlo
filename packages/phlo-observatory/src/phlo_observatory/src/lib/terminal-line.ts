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

async function refusal(answer: Response) {
  const text = await answer.text()
  try {
    return refusedSchema.parse(JSON.parse(text)).error.message
  } catch {
    return text || `Phlo API request failed (${answer.status}).`
  }
}

/** Opens a new terminal. Fails with the reason in words. */
export async function openTerminal(size: Size) {
  const answer = await fetch('/io/terminals', {
    method: 'POST',
    headers,
    body: JSON.stringify(size),
  })
  if (!answer.ok) throw new Error(await refusal(answer))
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
  /** Whether the line is up. */
  up: (up: boolean) => void
  /** It has ended. With a reason where the shell did not end by itself. */
  ended: (reason: string | null) => void
}

export class TerminalLine {
  private readonly stopped = new AbortController()
  private at = 0
  private typed = ''
  private size: Size | undefined
  private sending = false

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
        const answer = await fetch(
          `/io/terminals/${this.id}?start=${this.at}`,
          {
            headers,
            signal: this.stopped.signal,
          },
        )
        if (answer.status === 204)
          return this.hears.ended(answer.headers.get('phlo-terminal-said'))
        if ([404, 409].includes(answer.status))
          return this.hears.ended(await refusal(answer))
        if (!answer.ok || !answer.body) throw new Error('refused')
        failures = 0
        this.hears.up(true)
        await this.hear(answer, answer.body)
      } catch {
        if (this.over) return
        failures += 1
        this.hears.up(false)
        await pause(Math.min(500 * failures, 5000))
      }
    }
  }

  private async hear(answer: Response, body: ReadableStream<Uint8Array>) {
    const start = Number(answer.headers.get('phlo-terminal-start'))
    const now = Number(answer.headers.get('phlo-terminal-now'))
    const again = this.at === 0
    if (start !== this.at) this.hears.gap()
    this.at = start
    const reader = body.getReader()
    for (;;) {
      const { done, value } = await reader.read()
      if (done || this.over) return
      this.at += value.byteLength
      this.hears.words(value, again && this.at <= now)
    }
  }

  /** One request at a time, so that letters arrive in the order they were typed. */
  private async send() {
    if (this.sending) return
    this.sending = true
    let failures = 0
    while ((this.typed || this.size) && !this.over && failures < 5) {
      const typed = this.typed.slice(0, AT_ONCE)
      const size = this.size
      try {
        const answer = await fetch(`/io/terminals/${this.id}`, {
          method: 'POST',
          headers,
          body: JSON.stringify({ typed: typed || undefined, size }),
        })
        if (answer.status >= 500) throw new Error('refused')
        this.typed = this.typed.slice(typed.length)
        if (this.size === size) this.size = undefined
        failures = 0
      } catch {
        failures += 1
        await pause(300 * failures)
      }
    }
    this.sending = false
  }
}
