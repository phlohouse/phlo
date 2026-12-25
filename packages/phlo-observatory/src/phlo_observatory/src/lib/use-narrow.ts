/** Tells a screen that shows one pane at a time, such as a phone, from one with room for more. */
import * as React from 'react'

// Below Tailwind's `lg`, where the panes of a page fold into one.
const narrow = '(max-width: 1023px)'

const watch = (changed: () => void) => {
  const query = window.matchMedia(narrow)
  query.addEventListener('change', changed)
  return () => query.removeEventListener('change', changed)
}

/** The server cannot know, so it takes the screen for a wide one. */
export const useNarrow = () =>
  React.useSyncExternalStore(
    watch,
    () => window.matchMedia(narrow).matches,
    () => false,
  )
