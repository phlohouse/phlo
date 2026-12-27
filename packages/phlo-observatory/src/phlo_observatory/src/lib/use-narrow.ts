/** Tells a page with room for one part at a time, such as on a phone, from one with more. */
import * as React from 'react'
import { usePane } from '@/lib/panes/context'

// Below Tailwind's `lg`, where the parts of a page fold into one.
const small = '(max-width: 1023px)'

const watch = (changed: () => void) => {
  const query = window.matchMedia(small)
  query.addEventListener('change', changed)
  return () => query.removeEventListener('change', changed)
}

/**
 * Whether the page that asks is a narrow one, or outside of any page, the window. The server
 * cannot know, so it takes both for wide.
 */
export function useNarrow() {
  const inWindow = React.useSyncExternalStore(
    watch,
    () => window.matchMedia(small).matches,
    () => false,
  )
  return usePane()?.narrow ?? inWindow
}
