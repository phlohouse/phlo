/** Opens any link beside the page that is open, by Alt and a click, or by dragging it there. */
import * as React from 'react'
import { atEdge } from '@/lib/panes/geometry'
import { usePanes } from '@/lib/panes/context'

export const LINK = 'application/x-phlo-page'
export const PANE = 'application/x-phlo-pane'

const linkAt = (target: EventTarget | null) => {
  const link = target instanceof Element ? target.closest('a[href]') : null
  return link instanceof HTMLAnchorElement &&
    !link.hasAttribute('download') &&
    !link.target
    ? link
    : null
}

/** What is on its way to a new place: a pane, or a link when that is null. */
export type Dragged = { pane: string | null }

/** Follows Alt and a click, and says what is being dragged. */
export function useOpenedLinks() {
  const panes = usePanes()
  const latest = React.useRef(panes)
  latest.current = panes
  const [dragging, setDragging] = React.useState<Dragged | null>(null)
  React.useEffect(() => {
    const pageOf = (target: EventTarget | null) => {
      const link = linkAt(target)
      return link ? (latest.current?.pageAt(link.href) ?? null) : null
    }
    const onClick = (event: MouseEvent) => {
      if (!event.altKey || event.button || event.metaKey || event.ctrlKey)
        return
      const href = pageOf(event.target)
      if (href === null || !latest.current) return
      // The browser would download the page.
      event.preventDefault()
      event.stopPropagation()
      latest.current.openBeside(
        href,
        event.shiftKey
          ? {
              place: {
                beside: latest.current.now.focused,
                ...atEdge('bottom'),
              },
            }
          : undefined,
      )
    }
    const onDragStart = (event: DragEvent) => {
      const data = event.dataTransfer
      if (!data) return
      if (!data.types.includes(PANE)) {
        const href = pageOf(event.target)
        if (href === null) return
        data.setData(LINK, href)
        data.effectAllowed = 'copyLink'
      }
      // Chrome ends a drag when something comes to lie over it as it starts.
      const pane = data.getData(PANE) || null
      setTimeout(() => setDragging({ pane }), 0)
    }
    const over = () => setTimeout(() => setDragging(null), 0)
    window.addEventListener('click', onClick, true)
    // After the pane itself said that it is the one that moves.
    window.addEventListener('dragstart', onDragStart)
    window.addEventListener('dragend', over, true)
    window.addEventListener('drop', over, true)
    return () => {
      window.removeEventListener('click', onClick, true)
      window.removeEventListener('dragstart', onDragStart)
      window.removeEventListener('dragend', over, true)
      window.removeEventListener('drop', over, true)
    }
  }, [])
  return dragging
}
