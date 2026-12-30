/** Reads something a single time, for a page where someone works with what it said. */
import { errorWords } from '@phlo/observatory'
import * as React from 'react'

export function useOnce<T>(read: () => Promise<T>) {
  const [got, setGot] = React.useState<{
    value: T | null
    error: string | null
  }>({ value: null, error: null })
  const start = React.useEffectEvent(read)
  React.useEffect(() => {
    let here = true
    start().then(
      (value) => {
        if (here) setGot({ value, error: null })
      },
      (reason: unknown) => {
        if (here) setGot({ value: null, error: errorWords(reason) })
      },
    )
    return () => {
      here = false
    }
  }, [])
  return got
}
