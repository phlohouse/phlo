/** Does things with a change, one at a time, and reads the page again after each. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { errorWords } from '@/lib/words'

export function useActs() {
  const router = useRouter()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  /** Whether it worked. */
  const act = async (...steps: Array<() => Promise<unknown>>) => {
    setBusy(true)
    setError(null)
    try {
      for (const step of steps) await step()
      return true
    } catch (reason) {
      setError(errorWords(reason))
      return false
    } finally {
      // Also after a refusal: the page may be older than what refused it.
      await router.invalidate()
      setBusy(false)
    }
  }
  return { busy, error, act }
}
export type Acts = ReturnType<typeof useActs>
