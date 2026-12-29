/** Changes a folder of workbooks, loads it, and opens the page that follows the load. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { loadWorkbooks } from '@/lib/data/api/workbooks'
import { errorWords } from '@/lib/words'
import type { Answer } from '@/lib/data/api/workbooks'
import type { Env } from '@/lib/data/types'

const wait = 1500
const patience = 60

/** The orchestrator has to notice tables that were just made before it can load them. */
async function startLoad(env: Env, name: string) {
  for (let tries = 0; tries < patience; tries += 1) {
    const { run_id: run } = await loadWorkbooks({ data: { env, name } })
    if (run) return run
    await new Promise((resolve) => setTimeout(resolve, wait))
  }
  throw new Error(
    'The tables are made, but they are taking long to get ready. Choose Load now in a minute.',
  )
}

export function useWorkbooks(env: Env) {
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
      }
      setDoing('load')
      const run = await startLoad(env, name).catch((reason: unknown) => {
        // What was changed is kept, so its page is still the place to be.
        if (!change) throw reason
        return undefined
      })
      await navigate({
        to: '/workbooks/$name',
        params: { name },
        search: { env, run },
      })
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

export const workbookForm = (
  env: Env,
  file: File,
  rest: Record<string, string> = {},
) => {
  const data = new FormData()
  for (const [key, value] of Object.entries({ env, ...rest }))
    data.set(key, value)
  data.set('file', file)
  return data
}
