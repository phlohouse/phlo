/** Asks the lakehouse one question and waits for the answer. */
import * as React from 'react'
import { cancelQuery, getQuerySession, submitQuery } from '@/lib/data/api/query'
import { errorWords } from '@/lib/words'
import type { QueryResult } from '@/lib/data/api/query'
import type { Env } from '@/lib/data/types'

type Answer = { sql: string; result: QueryResult | null; error: string | null }

const over = ['completed', 'failed', 'cancelled']

export function useAnswer(env: Env, sql: string | null) {
  const [answer, setAnswer] = React.useState<Answer | null>(null)
  React.useEffect(() => {
    if (!sql) return
    let wanted = true
    let id: string | null = null
    const ask = async () => {
      try {
        let session = await submitQuery({ data: { env, sql } })
        id = session.id
        while (wanted && !over.includes(session.status)) {
          await new Promise((resolve) => setTimeout(resolve, 400))
          session = await getQuerySession({ data: { env, id: session.id } })
        }
        id = null
        if (wanted)
          setAnswer({
            sql,
            result: session.result,
            error: session.result
              ? null
              : (session.error ?? 'The question was stopped.'),
          })
      } catch (error) {
        if (wanted) setAnswer({ sql, result: null, error: errorWords(error) })
      }
    }
    void ask()
    return () => {
      wanted = false
      // Nobody is waiting for it any more.
      if (id)
        void cancelQuery({ data: { env, id } }).then(undefined, () => undefined)
    }
  }, [env, sql])
  return answer?.sql === sql ? answer : null
}
