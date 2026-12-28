/** Asks the project's language model for one thing, and follows the answer until it is there. */
import * as React from 'react'
import { askAssistant, getAsk, stopAsk } from './data/api/assistant'
import { isAway } from './data/api/client'
import { errorWords } from './words'
import type { Ask, NewAsk } from './data/api/assistant'
import type { Env } from './data/types'

const pause = (ms: number) =>
  new Promise((resolve) => window.setTimeout(resolve, ms))
const slowest = 1500
const mostMisses = 5
// phlo starts again with some settings, and the answer itself can have changed one.
const longestAway = 120_000

export type Asking = ReturnType<typeof useAsk>

export function useAsk(
  env: Env,
  /** phlo keeps the answer for later, so it goes on when someone leaves the page. */
  { goesOn = false }: { goesOn?: boolean } = {},
) {
  const [asked, setAsked] = React.useState<Ask | null>(null)
  const [starting, setStarting] = React.useState(false)
  const [trouble, setTrouble] = React.useState<string | null>(null)
  // Whoever asks again, stops or leaves the page no longer waits for the last answer.
  const turn = React.useRef(0)
  const working = React.useRef<string | null>(null)

  const letGo = React.useCallback(() => {
    turn.current += 1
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
      if (id && !goesOn)
        void stopAsk({ data: { env, id } }).catch(() => undefined)
    }
  }, [env, goesOn, letGo])

  const follow = async (first: Ask, mine: number) => {
    let now = first
    let wait = 300
    let misses = 0
    let heard = Date.now()
    setAsked(now)
    while (now.state === 'working') {
      working.current = now.id
      await pause(wait)
      if (turn.current !== mine) return null
      try {
        now = await getAsk({ data: { env, id: now.id } })
        misses = 0
        heard = Date.now()
      } catch (error) {
        misses += 1
        // The browser says TypeError when Observatory itself starts again.
        const away = isAway(error) || error instanceof TypeError
        const patient = away && Date.now() - heard < longestAway
        if (misses >= mostMisses && !patient) throw error
        wait = slowest
        continue
      }
      if (turn.current !== mine) return null
      setAsked(now)
      wait = Math.min(wait * 1.3, slowest)
    }
    working.current = null
    return now
  }

  /** Begins, and gives the answer once there is one. Null when there is none. */
  const run = async (begin: () => Promise<Ask>) => {
    letGo()
    const mine = turn.current
    setStarting(true)
    setTrouble(null)
    setAsked(null)
    try {
      const first = await begin()
      if (turn.current !== mine) {
        // It was let go before there was anything to stop.
        if (!(goesOn && left.current))
          void stopAsk({ data: { env, id: first.id } }).catch(() => undefined)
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
      if (turn.current === mine) setStarting(false)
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
    trouble: trouble ?? (asked?.state === 'failed' ? asked.why : null),
    ask: (ask: NewAsk) => run(() => askAssistant({ data: { env, ask } })),
    run,
    clear,
    stop: async () => {
      const id = clear()
      if (id) await stopAsk({ data: { env, id } }).catch(() => undefined)
    },
  }
}
