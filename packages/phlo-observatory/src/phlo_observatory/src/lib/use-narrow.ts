/** Tells a page with room for one part at a time, such as on a phone, from one with more. */
import { usePane } from '@/lib/panes/context'

/** The server cannot know, so it takes the page for a wide one. */
export const useNarrow = () => usePane()?.narrow ?? false
