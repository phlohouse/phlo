/** Starts a load of a table made from files, and opens the page that follows it. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { loadFileTable } from '@/lib/data/api/file-tables'
import { errorWords } from '@/lib/words'
import type { Env } from '@/lib/data/types'

const pause = 1500
const patience = 60

/** The orchestrator has to notice a table that was just made before it can load it. */
export async function startLoad(env: Env, table: string) {
  for (let tries = 0; tries < patience; tries += 1) {
    const { run_id: run } = await loadFileTable({ data: { env, table } })
    if (run) return run
    await new Promise((resolve) => setTimeout(resolve, pause))
  }
  throw new Error(
    'The table is made, but it is taking long to get ready. Open it under Tables in a minute and choose Update now.',
  )
}

/** Do something to a table, then load it. `doing` says which of the two is going on. */
export function useLoad(env: Env, table: string) {
  const navigate = useNavigate()
  const [doing, setDoing] = React.useState<'change' | 'load' | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const load = async (change?: () => Promise<unknown>) => {
    setError(null)
    try {
      if (change) {
        setDoing('change')
        await change()
      }
      setDoing('load')
      const run = await startLoad(env, table)
      await navigate({
        to: '/file-tables/$table',
        params: { table },
        search: { env, run },
      })
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setDoing(null)
    }
  }
  return { doing, error, setError, load }
}
