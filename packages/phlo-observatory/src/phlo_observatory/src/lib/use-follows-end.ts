/** Keeps the newest line of a box in sight, unless someone scrolled up to read. */
import * as React from 'react'

export function useFollowsEnd<T extends HTMLElement>(length: number) {
  const ref = React.useRef<T>(null)
  const follows = React.useRef(true)
  React.useEffect(() => {
    if (ref.current && follows.current)
      ref.current.scrollTop = ref.current.scrollHeight
  }, [length])
  const onScroll = ({ currentTarget: at }: React.UIEvent<T>) => {
    follows.current = at.scrollHeight - at.scrollTop - at.clientHeight < 24
  }
  return { ref, onScroll }
}
