/** Changes a folder of workbooks, loads it, and opens the page that follows the load. */
import { errorWords, leadsTo, readAgain } from '@phlo/observatory'
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { loadWorkbooks } from './api'
import type { Answer } from '@phlo/observatory'

const wait = 1500
const patience = 60

/** The orchestrator has to notice tables that were just made before it can load them. */
async function startLoad(env: string, name: string) {
  for (let tries = 0; tries < patience; tries += 1) {
    const { run_id: run } = await loadWorkbooks({ env, name })
    if (run) return run
    await new Promise((resolve) => setTimeout(resolve, wait))
  }
  throw new Error(
    'The tables are made, but they are taking long to get ready. Choose Load now in a minute.',
  )
}

export function useWorkbooks(env: string) {
  const navigate = useNavigate()
  const [doing, setDoing] = React.useState<'change' | 'load' | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  /** Makes a change first, if there is one. True once the load has started. */
  const load = async (
    name: string,
    change?: () => Promise<Answer<unknown>>,
    done?: () => void,
  ) => {
    setError(null)
    try {
      if (change) {
        setDoing('change')
        const answer = await change()
        if (answer.state === 'refused') {
          setError(answer.message)
          return false
        }
        done?.()
        void readAgain('workbooks', env)
      }
      setDoing('load')
      const run = await startLoad(env, name).catch((reason: unknown) => {
        // What was changed is kept, so its page is still the place to be.
        if (!change) throw reason
        return undefined
      })
      await navigate(leadsTo(`/workbooks/${name}`, { env, run }))
      return true
    } catch (reason) {
      setError(errorWords(reason))
      return false
    } finally {
      setDoing(null)
    }
  }
  return { doing, error, setError, load }
}
