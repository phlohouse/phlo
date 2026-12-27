/** Keeps a page that someone leaves open up to date. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import { usePane } from '@/lib/panes/context'
import { answers } from '@/lib/reach'

/** Read the page again every `seconds` while it is in view. */
export function useRefresh(seconds: number, enabled = true) {
  const router = useRouter()
  const inSight = usePane()?.inSight ?? true
  const wasHidden = React.useRef(false)
  React.useEffect(() => {
    if (!enabled) return
    if (!inSight) {
      wasHidden.current = true
      return
    }
    let reading = false
    const read = async () => {
      if (reading || document.hidden) return
      // Reading again gives up what is still being read. A page whose answers
      // take longer than `seconds` would then never show any of them.
      if (router.state.matches.some((match) => match.isFetching)) return
      reading = true
      try {
        // A page that cannot be read again is better than none, so it stays.
        if (await answers()) await router.invalidate()
      } finally {
        reading = false
      }
    }
    const timer = window.setInterval(() => void read(), seconds * 1000)
    // Coming back to a tab that was left for a while shows what is true now.
    const returned = () => void read()
    document.addEventListener('visibilitychange', returned)
    if (wasHidden.current) returned()
    wasHidden.current = false
    return () => {
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', returned)
    }
  }, [router, seconds, enabled, inSight])
}
