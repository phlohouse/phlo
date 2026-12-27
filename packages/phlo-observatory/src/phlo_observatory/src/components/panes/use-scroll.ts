/** Puts a list back where it was when someone goes back to it in a pane. */
import * as React from 'react'

/** How long a page may take to be as long as it was. */
const READ_MS = 10_000

const left = new WeakMap<object, Map<string, Map<string, number>>>()

/** Pages have no names for what scrolls in them, but they draw the same boxes each time. */
function nameOf(root: HTMLElement, element: Element) {
  const path: Array<number> = []
  let at: Element | null = element
  while (at && at !== root) {
    const parent: Element | null = at.parentElement
    path.unshift(parent ? [...parent.children].indexOf(at) : 0)
    at = parent
  }
  return path.join('.')
}

function named(root: HTMLElement, name: string) {
  let at: Element | undefined = root
  for (const index of name.split('.')) at = at?.children[Number(index)]
  return at
}

/**
 * `of` is what the pages belong to, such as the router of a pane, and `page` is one step in
 * its history. What is remembered goes with `of`.
 */
export function useScroll(
  root: React.RefObject<HTMLElement | null>,
  of: object,
  page: string,
) {
  const putting = React.useRef(false)
  const onScrollCapture = React.useCallback(
    ({ target }: React.UIEvent) => {
      if (!root.current || !(target instanceof Element) || putting.current)
        return
      const pages = left.get(of) ?? new Map<string, Map<string, number>>()
      const kept = pages.get(page) ?? new Map<string, number>()
      kept.set(nameOf(root.current, target), target.scrollTop)
      left.set(of, pages.set(page, kept))
    },
    [root, of, page],
  )
  React.useEffect(() => {
    const element = root.current
    const kept = left.get(of)?.get(page)
    if (!element || !kept?.size) return
    const waiting = new Map(kept)
    const until = performance.now() + READ_MS
    let frame = 0
    const over = () => {
      cancelAnimationFrame(frame)
      putting.current = false
      for (const type of touches) element.removeEventListener(type, over)
    }
    // Whoever scrolls meanwhile knows better where they want to be.
    const touches = ['wheel', 'touchstart', 'keydown', 'pointerdown'] as const
    for (const type of touches)
      element.addEventListener(type, over, { passive: true })
    putting.current = true
    const put = () => {
      for (const [name, top] of waiting) {
        const box = named(element, name)
        if (!box || box.scrollHeight - box.clientHeight < top - 1) continue
        box.scrollTop = top
        waiting.delete(name)
      }
      if (waiting.size && performance.now() < until)
        frame = requestAnimationFrame(put)
      else over()
    }
    frame = requestAnimationFrame(put)
    return over
  }, [root, of, page])
  return onScrollCapture
}
