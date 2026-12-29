/** The server's time, second by second, while something goes on. */
import * as React from 'react'

/** `at` is what the server's clock said when it answered. The one here can be wrong. */
export function useNow(at: string, goes: boolean) {
  const [passed, setPassed] = React.useState({ at, ms: 0 })
  React.useEffect(() => {
    if (!goes) return
    const began = performance.now()
    const timer = window.setInterval(
      () => setPassed({ at, ms: performance.now() - began }),
      1000,
    )
    return () => window.clearInterval(timer)
  }, [at, goes])
  return passed.at === at && passed.ms
    ? new Date(Date.parse(at) + passed.ms).toISOString()
    : at
}
