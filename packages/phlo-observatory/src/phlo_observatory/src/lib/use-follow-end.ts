/** Keeps the end of something that grows in sight, until someone scrolls up to read. */
import * as React from 'react'

const near = 40

export function useFollowEnd() {
  const [list, setList] = React.useState<HTMLElement | null>(null)
  const [inside, setInside] = React.useState<HTMLElement | null>(null)
  const follows = React.useRef(true)
  const top = React.useRef(0)
  React.useLayoutEffect(() => {
    if (!list || !inside) return
    const toTheEnd = () => {
      if (!follows.current) return
      list.scrollTop = list.scrollHeight
      // Whoever scrolls up before the browser tells of this one went up from here.
      top.current = list.scrollTop
    }
    toTheEnd()
    // Whatever makes it longer counts: words, look-ups, and offers that load later.
    const sizes = new ResizeObserver(toTheEnd)
    sizes.observe(inside)
    sizes.observe(list)
    const onScroll = () => {
      const left = list.scrollHeight - list.scrollTop - list.clientHeight
      // It can have grown since it was scrolled to the end. Only going up means someone left.
      if (list.scrollTop < top.current) follows.current = left <= 1
      else if (left < near) follows.current = true
      top.current = list.scrollTop
    }
    const onClick = ({ target }: MouseEvent) => {
      // Whoever unfolds something wants to read it from its start.
      if (target instanceof Element && target.closest('summary'))
        follows.current = false
    }
    list.addEventListener('scroll', onScroll)
    list.addEventListener('click', onClick)
    return () => {
      sizes.disconnect()
      list.removeEventListener('scroll', onScroll)
      list.removeEventListener('click', onClick)
    }
  }, [list, inside])
  /** Goes to the end, also for someone who had scrolled up. */
  const follow = React.useCallback(() => {
    follows.current = true
    if (!list) return
    list.scrollTop = list.scrollHeight
    top.current = list.scrollTop
  }, [list])
  return { list: setList, inside: setInside, follow }
}
