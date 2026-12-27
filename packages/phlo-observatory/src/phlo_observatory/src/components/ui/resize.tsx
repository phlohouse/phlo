/** The line between two parts of a page. Dragging it gives one of them more room. */
import * as React from 'react'
import { keepSize, showSize } from '@/lib/sizes'
import { cn } from '@/lib/utils'

const step = 16
/** Larger than any window. */
const beyond = 99_999

/** What gets the size: the element before the line or after it, or the one whose edge it is. */
type Sizes = 'before' | 'after' | 'from-left-edge' | 'from-right-edge'

function partOf(line: HTMLElement, sizes: Sizes) {
  if (sizes === 'before') return line.previousElementSibling
  return sizes === 'after' ? line.nextElementSibling : line.parentElement
}

/** The page has its own thin line there. Only this small grip shows that it can be moved. */
export const Grip = ({ up, dragging }: { up: boolean; dragging: boolean }) => (
  <div
    className={cn(
      'absolute top-1/2 left-1/2 -translate-1/2 rounded-full bg-faint opacity-0 transition-opacity group-hover/line:opacity-100 group-focus-visible/line:bg-foreground group-focus-visible/line:opacity-100',
      up ? 'h-[3px] w-8' : 'h-8 w-[3px]',
      dragging && 'opacity-100',
    )}
  />
)

export function ResizeLine({
  name,
  label,
  sizes,
  up = false,
  className,
}: {
  /** What its size is kept under. The part itself reads it with `sized`. */
  name: string
  /** What gets the size, for someone who can't see the line. */
  label: string
  sizes: Sizes
  /** The line lies flat, and changes a height. */
  up?: boolean
  /**
   * Shows it where the two parts are side by side, and moves it onto the middle of what is
   * drawn between them: half a pixel for a border, more for a gap.
   */
  className: string
}) {
  const line = React.useRef<HTMLDivElement>(null)
  const drag = React.useRef<{ from: number; size: number; moved: boolean }>(
    null,
  )
  const [now, setNow] = React.useState({ size: 0, least: 0, most: 0 })
  const [dragging, setDragging] = React.useState(false)
  // Going right or down, what lies before the line grows and what lies after it shrinks.
  const grows = sizes === 'before' || sizes === 'from-right-edge' ? 1 : -1

  const measure = React.useCallback(() => {
    const box = line.current
      ? partOf(line.current, sizes)?.getBoundingClientRect()
      : undefined
    return Math.round((up ? box?.height : box?.width) ?? 0)
  }, [sizes, up])
  React.useEffect(() => {
    const size = measure()
    setNow({ size, least: 0, most: size })
  }, [measure])
  /** Its styles say how small and how large it can be, so try both before anything is drawn. */
  const look = () => {
    const root = document.documentElement.style
    const before = root.getPropertyValue(`--size-${name}`)
    const size = measure()
    showSize(name, 0)
    const least = measure()
    showSize(name, beyond)
    const most = measure()
    showSize(name, before ? parseFloat(before) : null)
    setNow({ size, least, most })
  }

  /** Keeps what the part really became, so that the next drag starts where the line is. */
  const settle = () => {
    keepSize(name, measure())
    look()
  }
  const reset = () => {
    keepSize(name, null)
    look()
  }
  const stop = () => {
    if (drag.current?.moved) settle()
    drag.current = null
    setDragging(false)
  }

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.metaKey || event.ctrlKey || event.altKey) return
    const by = (event.shiftKey ? 4 : 1) * step * grows
    const to: Record<string, number | undefined> = {
      [up ? 'ArrowDown' : 'ArrowRight']: measure() + by,
      [up ? 'ArrowUp' : 'ArrowLeft']: measure() - by,
      Home: 0,
      End: beyond,
    }
    if (event.key === 'Enter') reset()
    else {
      const size = to[event.key]
      if (size === undefined) return
      showSize(name, Math.max(0, size))
      settle()
    }
    event.preventDefault()
  }

  // reason: a separator that can be moved is a control, which these two rules don't know.
  /* eslint-disable jsx-a11y/no-noninteractive-element-interactions, jsx-a11y/no-noninteractive-tabindex */
  return (
    <div
      ref={line}
      role="separator"
      aria-label={label}
      aria-orientation={up ? 'horizontal' : 'vertical'}
      aria-valuenow={now.size}
      aria-valuemin={now.least}
      aria-valuemax={now.most}
      aria-valuetext={`${now.size} pixels`}
      tabIndex={0}
      title="Drag to resize. Double-click for the usual size."
      onFocus={look}
      onKeyDown={onKeyDown}
      onDoubleClick={reset}
      onMouseDown={(event) => {
        // The line leaves the place it was grabbed at. The browser would then drag the link or
        // the text that is there now, and end this drag.
        event.preventDefault()
        event.currentTarget.focus()
      }}
      onPointerDown={(event) => {
        if (event.button !== 0) return
        event.currentTarget.setPointerCapture(event.pointerId)
        drag.current = {
          from: up ? event.clientY : event.clientX,
          size: measure(),
          moved: false,
        }
        setDragging(true)
      }}
      onPointerMove={(event) => {
        const start = drag.current
        if (!start) return
        const by = (up ? event.clientY : event.clientX) - start.from
        // A shaky click is no drag.
        if (!start.moved && Math.abs(by) < 3) return
        start.moved = true
        showSize(name, Math.max(0, start.size + by * grows))
      }}
      onPointerUp={stop}
      onPointerCancel={stop}
      onLostPointerCapture={stop}
      className={cn(
        // It takes no room between the parts: what can be grabbed lies over both their edges.
        'group/line z-20 hidden shrink-0 touch-none outline-none select-none',
        up
          ? 'h-2 cursor-row-resize py-[3px]'
          : 'w-2 cursor-col-resize px-[3px]',
        sizes === 'from-left-edge' && 'absolute inset-y-0 -left-1',
        sizes === 'from-right-edge' && 'absolute inset-y-0 -right-1',
        (sizes === 'before' || sizes === 'after') &&
          (up ? 'relative -my-1' : 'relative -mx-1'),
        className,
      )}
    >
      <Grip up={up} dragging={dragging} />
    </div>
  )
}
