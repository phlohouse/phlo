/** Asks the project's language model for one thing, and follows the answer until it is there. */
import * as React from 'react'
import { askAssistant, getAsk, stopAsk } from './data/api/assistant'
import { isRestarting } from './data/api/client'
import { errorWords } from './words'
import type { Ask, NewAsk } from './data/api/assistant'
import type { Env } from './data/types'

const pause = (ms: number) =>
  new Promise((resolve) => window.setTimeout(resolve, ms))
const slowest = 1500
const mostMisses = 5
// phlo starts again with some settings and tools, and the answer itself can have done that.
const longestAway = 600_000

/** A question that is sent twice with the same id is asked once. */
export const newAskId = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (byte) =>
    byte.toString(16).padStart(2, '0'),
  ).join('')

/** Tells phlo to stop, also when it only hears it once it is back. */
async function stopSurely(env: Env, id: string) {
  const since = Date.now()
  while (Date.now() - since < longestAway) {
    try {
      await stopAsk({ data: { env, id } })
      return
    } catch (error) {
      if (!isRestarting(error)) return
    }
    await pause(slowest)
  }
}

export type Asking = ReturnType<typeof useAsk>

export function useAsk(
  env: Env,
  /** phlo keeps the answer for later, so it goes on when someone leaves the page. */
  { goesOn = false }: { goesOn?: boolean } = {},
) {
  const [asked, setAsked] = React.useState<Ask | null>(null)
  const [starting, setStarting] = React.useState(false)
  const [trouble, setTrouble] = React.useState<string | null>(null)
  const [away, setAway] = React.useState(false)
  // Whoever asks again, stops or leaves the page no longer waits for the last answer.
  const turn = React.useRef(0)
  const working = React.useRef<string | null>(null)

  const letGo = React.useCallback(() => {
    turn.current += 1
    setAway(false)
    const id = working.current
    working.current = null
    return id
  }, [])

  const left = React.useRef(false)
  React.useEffect(() => {
    left.current = false
    return () => {
      left.current = true
      const id = letGo()
      // Nobody will see the answer, so the model need not go on.
      if (id && !goesOn) void stopSurely(env, id)
    }
  }, [env, goesOn, letGo])

  /** Gives what phlo answers, and waits for it while it starts again. */
  const patiently = async (
    ask: () => Promise<Ask>,
    mine: number,
    allowed: number,
  ) => {
    const since = Date.now()
    for (let misses = 1; ; misses += 1) {
      try {
        const now = await ask()
        if (turn.current === mine) setAway(false)
        return now
      } catch (error) {
        if (turn.current !== mine) return null
        const restarts = isRestarting(error)
        if (restarts ? Date.now() - since > longestAway : misses >= allowed)
          throw error
        setAway(restarts)
      }
      await pause(slowest)
      if (turn.current !== mine) return null
    }
  }

  const follow = async (first: Ask, mine: number) => {
    let now = first
    let wait = 300
    setAsked(now)
    while (now.state === 'working') {
      working.current = now.id
      await pause(wait)
      if (turn.current !== mine) return null
      const { id } = now
      const next = await patiently(
        () => getAsk({ data: { env, id } }),
        mine,
        mostMisses,
      )
      if (!next) return null
      now = next
      if (turn.current !== mine) return null
      setAsked(now)
      wait = Math.min(wait * 1.3, slowest)
    }
    working.current = null
    return now
  }

  /**
   * Begins, and gives the answer once there is one. Null when there is none. It begins again
   * after a restart of phlo, so it has to be the same question then.
   */
  const run = async (begin: () => Promise<Ask>) => {
    letGo()
    const mine = turn.current
    setStarting(true)
    setTrouble(null)
    setAsked(null)
    try {
      const first = await patiently(begin, mine, 1)
      if (!first) return null
      if (turn.current !== mine) {
        // It was let go before there was anything to stop.
        if (!(goesOn && left.current)) void stopSurely(env, first.id)
        return null
      }
      setStarting(false)
      const last = await follow(first, mine)
      return last?.state === 'done' ? last : null
    } catch (error) {
      if (turn.current === mine) {
        const why = errorWords(error)
        setTrouble(why)
        // Nobody follows it any more, so it must not look as if it still goes on.
        setAsked((last) => last && { ...last, state: 'failed', why })
      }
      return null
    } finally {
      if (turn.current === mine) {
        setStarting(false)
        setAway(false)
      }
    }
  }

  const clear = () => {
    const id = letGo()
    setStarting(false)
    setTrouble(null)
    setAsked(null)
    return id
  }

  return {
    /** The question, with as much of the answer as there is. */
    asked,
    busy: starting || asked?.state === 'working',
    doing: starting ? 'Asking' : (asked?.doing ?? 'Asking'),
    /** phlo does not answer now, and this goes on by itself once it does. */
    away,
    trouble: trouble ?? (asked?.state === 'failed' ? asked.why : null),
    ask: (ask: NewAsk) => {
      const id = newAskId()
      return run(() => askAssistant({ data: { env, ask: { id, ...ask } } }))
    },
    run,
    clear,
    stop: async () => {
      const id = clear()
      if (id) await stopSurely(env, id)
    },
  }
}
