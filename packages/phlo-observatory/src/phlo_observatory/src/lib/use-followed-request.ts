/** Follows one thing that an agent asked for, also while someone decides about it elsewhere. */
import * as React from 'react'
import { getAgentRequest } from './data/api/requests'
import { isDecided, waits } from './requests'
import { errorWords } from './words'
import type { AgentRequest } from './data/api/requests'
import type { Env } from './data/types'

const whileItRuns = 1000
const whileItWaits = 10_000

/** `onOver` hears of an end that came after this began to look. */
export function useFollowedRequest(
  env: Env,
  id: string | null,
  onOver?: (request: AgentRequest) => void,
) {
  const [request, setRequest] = React.useState<AgentRequest | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  // Counts up to look again at once, such as after a decision.
  const [asked, lookAgain] = React.useReducer((count: number) => count + 1, 0)
  const over = React.useRef(onOver)
  over.current = onOver
  const wasOpen = React.useRef(false)
  React.useEffect(() => {
    if (!id) return
    let gone = false
    let timer: number
    const look = async () => {
      let wait = whileItWaits
      try {
        const now = await getAgentRequest({ data: { env, id } })
        if (gone) return
        setError(null)
        setRequest(now)
        if (isDecided(now)) {
          if (wasOpen.current) over.current?.(now)
          wasOpen.current = false
          return
        }
        wasOpen.current = true
        if (!waits(now)) wait = whileItRuns
      } catch (reason) {
        if (gone) return
        setError(errorWords(reason))
      }
      timer = window.setTimeout(() => void look(), wait)
    }
    void look()
    return () => {
      gone = true
      window.clearTimeout(timer)
    }
  }, [env, id, asked])
  return { request, error, lookAgain }
}
