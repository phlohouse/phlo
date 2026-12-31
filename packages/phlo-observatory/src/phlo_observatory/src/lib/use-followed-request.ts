/** Follows one thing that an agent asked for, also while someone decides about it elsewhere. */
import * as React from 'react'
import { isRestarting } from './data/api/client'
import { decideAgentRequest, getAgentRequest } from './data/api/requests'
import { isDecided, waits } from './requests'
import { errorWords } from './words'
import type { AgentRequest } from './data/api/requests'
import type { Env } from './data/types'

const whileItRuns = 1000
const whileItWaits = 10_000
const whileAway = 1500

/** `onOver` hears of an end that came after this began to look. */
export function useFollowedRequest(
  env: Env,
  id: string | null,
  onOver?: (request: AgentRequest) => void,
) {
  const [request, setRequest] = React.useState<AgentRequest | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [away, setAway] = React.useState(false)
  // Counts up to look again at once, such as after a decision.
  const [asked, lookAgain] = React.useReducer((count: number) => count + 1, 0)
  const over = React.useRef(onOver)
  over.current = onOver
  const wasOpen = React.useRef(false)
  React.useEffect(() => {
    if (!id) return
    let gone = false
    let timer: number
    let ran = false
    const look = async () => {
      let wait = whileItWaits
      try {
        let now = await getAgentRequest({ data: { env, id } })
        if (now.interrupted && ran)
          // All of it was approved already, so nobody has to do that again.
          now = await decideAgentRequest({
            data: { env, id, decision: 'go_on' },
          }).catch(() => now)
        if (gone) return
        ran ||= now.state === 'running'
        setError(null)
        setAway(false)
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
        const restarts = isRestarting(reason)
        if (restarts) wait = whileAway
        setAway(restarts)
        setError(restarts ? null : errorWords(reason))
      }
      timer = window.setTimeout(() => void look(), wait)
    }
    void look()
    return () => {
      gone = true
      window.clearTimeout(timer)
    }
  }, [env, id, asked])
  return { request, error, away, lookAgain }
}
