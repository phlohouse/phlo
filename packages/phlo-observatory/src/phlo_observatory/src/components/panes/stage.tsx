/** Draws the panes: each page where it lies, the lines between them, and where one can go. */
import * as React from 'react'
import {
  RouterContextProvider,
  RouterProvider,
  useRouterState,
} from '@tanstack/react-router'
import {
  ArrowLeftIcon,
  ExternalLinkIcon,
  Maximize2Icon,
  Minimize2Icon,
  XIcon,
} from 'lucide-react'
import { LEAST, MAIN, fits, movedPane } from '@/lib/panes/arrangement'
import { PaneContext, usePaneTitle, usePanes } from '@/lib/panes/context'
import { atEdge, edgeAt, layoutOf, lengthOf } from '@/lib/panes/geometry'
import { addPane, evenSplit, paneIds, resizeSplit } from '@/lib/panes/tree'
import { cn } from '@/lib/utils'
import { Button, buttonVariants } from '@/components/ui/button'
import { Grip } from '@/components/ui/resize'
import { LINK, PANE, useOpenedLinks } from './links'
import { useScroll } from './use-scroll'
import type { Dragged } from './links'
import type { Divider, Edge, Rect } from '@/lib/panes/geometry'
import type { AnyRouter } from '@tanstack/react-router'
import type { Panes } from '@/lib/panes/context'

const percent = (part: number) => `${part * 100}%`
const box = ({ x, y, w, h }: Rect) => ({
  left: percent(x),
  top: percent(y),
  width: percent(w),
  height: percent(h),
})
/** From here on `@two/page:` holds, and a page has room for two parts beside each other. */
const PAGE_WIDE = 760
const whole: Rect = { x: 0, y: 0, w: 1, h: 1 }

/** Every page that is open. `children` is the page of the browser's address. */
export function PaneStage({ children }: { children: React.ReactNode }) {
  const panes = usePanes()
  const dragging = useOpenedLinks()
  if (!panes) return <>{children}</>
  const { now, crowded, stage, routerOf } = panes
  const { panes: rects, dividers } = layoutOf(now.tree)
  const split = now.tree.type === 'split'
  const alone = split && (now.alone || crowded)
  return (
    <>
      {alone ? <PaneTabs panes={panes} /> : null}
      <div ref={stage} className="relative min-h-0 flex-1">
        {/* In the order that they were opened. One that moved would start its page again. */}
        {[MAIN, ...Object.keys(now.hrefs)].map((id) => (
          <PaneBox
            key={id}
            id={id}
            rect={alone ? whole : (rects.get(id) ?? whole)}
            inSight={!alone || id === now.focused}
            bar={split && !alone}
            panes={panes}
            dragging={dragging}
          >
            {id === MAIN ? (
              <RouterContextProvider router={routerOf(MAIN)}>
                {children}
              </RouterContextProvider>
            ) : (
              <RouterProvider router={routerOf(id)} />
            )}
          </PaneBox>
        ))}
        {alone
          ? null
          : dividers.map((divider) => (
              <PaneLine
                key={`${divider.splitId} ${divider.index}`}
                divider={divider}
                panes={panes}
              />
            ))}
      </div>
    </>
  )
}

function PaneBox({
  id,
  rect,
  inSight,
  bar,
  panes,
  dragging,
  children,
}: {
  id: string
  rect: Rect
  inSight: boolean
  bar: boolean
  panes: Panes
  dragging: Dragged | null
  children: React.ReactNode
}) {
  const title = usePaneTitle(id)
  const split = panes.now.tree.type === 'split'
  const focused = panes.now.focused === id
  // Before it is measured it counts as wide, as it does on the server.
  const width = panes.size ? panes.size.width * rect.w : PAGE_WIDE
  const narrow = width < PAGE_WIDE
  const pane = React.useMemo(
    () => ({ id, inSight, narrow }),
    [id, inSight, narrow],
  )
  const work = () => {
    if (!focused) panes.change((now) => ({ ...now, focused: id }))
  }
  return (
    <div
      data-pane={id}
      hidden={!inSight}
      {...(split
        ? { role: 'region', 'aria-label': title, tabIndex: -1 }
        : undefined)}
      onPointerDownCapture={work}
      onFocusCapture={work}
      style={box(rect)}
      className={cn(
        'absolute flex-col overflow-hidden outline-none',
        inSight ? 'flex' : 'hidden',
      )}
    >
      {bar ? (
        <PaneBar id={id} title={title} focused={focused} panes={panes} />
      ) : null}
      <PaneContext value={pane}>
        <PaneBody router={panes.routerOf(id)} own={id !== MAIN}>
          {children}
        </PaneBody>
      </PaneContext>
      {dragging && inSight ? (
        <DropPlace id={id} moves={dragging.pane} panes={panes} />
      ) : null}
    </div>
  )
}

function PaneBody({
  router,
  own,
  children,
}: {
  router: AnyRouter
  /** The browser does this for its own address. */
  own: boolean
  children: React.ReactNode
}) {
  const root = React.useRef<HTMLDivElement>(null)
  const page = useRouterState({
    router,
    select: ({ location }): string => location.state.__TSR_key ?? location.href,
  })
  const onScroll = useScroll(root, router, page)
  return (
    <div
      ref={root}
      onScrollCapture={own ? onScroll : undefined}
      className="@container/page flex min-h-0 flex-1 flex-col"
    >
      {children}
    </div>
  )
}

function PaneBar({
  id,
  title,
  focused,
  panes,
}: {
  id: string
  title: string
  focused: boolean
  panes: Panes
}) {
  const router = panes.routerOf(id)
  const href = useRouterState({
    router,
    select: ({ location }): string => location.href,
  })
  const canGoBack = useRouterState({
    router,
    select: ({ location }) => Boolean(location.state.__TSR_index),
  })
  return (
    <div
      draggable
      onDragStart={(event) => {
        // A link in it is dragged as a link.
        if (event.target !== event.currentTarget) return
        event.dataTransfer.setData(PANE, id)
        event.dataTransfer.effectAllowed = 'move'
      }}
      title="Drag it to another place"
      className={cn(
        'flex h-7 shrink-0 cursor-grab items-center gap-0.5 border-b border-line pr-1 pl-1.5 text-[12.5px]',
        focused
          ? 'bg-nav-on font-medium text-foreground'
          : 'bg-sunken text-muted-foreground',
      )}
    >
      {canGoBack ? (
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label="Back"
          title="Back to the page before"
          onClick={() => void panes.back(id)}
        >
          <ArrowLeftIcon />
        </Button>
      ) : null}
      <span className="mr-auto min-w-0 truncate pl-1.5">{title}</span>
      <a
        href={href}
        target="_blank"
        rel="noreferrer"
        draggable={false}
        aria-label="Open in a new tab"
        title="Open in a new tab"
        className={buttonVariants({ variant: 'ghost', size: 'icon-sm' })}
      >
        <ExternalLinkIcon />
      </a>
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label="Show it alone"
        title="Show it alone. The others stay open."
        onClick={() => {
          panes.focus(id)
          panes.setAlone(true)
        }}
      >
        <Maximize2Icon />
      </Button>
      <CloseButton id={id} title={title} panes={panes} />
    </div>
  )
}

const CloseButton = ({
  id,
  title,
  panes,
}: {
  id: string
  title: string
  panes: Panes
}) => (
  <Button
    variant="ghost"
    size="icon-sm"
    aria-label={`Close ${title}`}
    title="Close"
    onClick={() => void panes.close(id)}
  >
    <XIcon />
  </Button>
)

/** All panes in a row, while the room shows only one of them. */
function PaneTabs({ panes }: { panes: Panes }) {
  return (
    <div className="flex h-9 shrink-0 items-center gap-1 border-b border-line bg-sunken px-1.5 lg:h-7">
      <ul
        aria-label="Open pages"
        className="m-0 flex min-w-0 flex-1 list-none gap-1 overflow-x-auto p-0 [scrollbar-width:none]"
      >
        {paneIds(panes.now.tree).map((id) => (
          <PaneTab key={id} id={id} panes={panes} />
        ))}
      </ul>
      {panes.crowded ? null : (
        <Button variant="ghost" size="sm" onClick={() => panes.setAlone(false)}>
          <Minimize2Icon /> Show all
        </Button>
      )}
    </div>
  )
}

function PaneTab({ id, panes }: { id: string; panes: Panes }) {
  const title = usePaneTitle(id)
  const on = panes.now.focused === id
  return (
    <li
      className={cn(
        'flex max-w-[220px] shrink-0 items-center rounded-md',
        on ? 'bg-nav-on' : 'hover:bg-nav-hover',
      )}
    >
      <Button
        variant="ghost"
        size="sm"
        aria-current={on ? 'true' : undefined}
        className="min-w-0 hover:bg-transparent"
        onClick={() => panes.focus(id)}
      >
        <span className="truncate">{title}</span>
      </Button>
      <CloseButton id={id} title={title} panes={panes} />
    </li>
  )
}

const step = 16

/** The line between two panes. It works as the lines between the parts of a page do. */
function PaneLine({ divider, panes }: { divider: Divider; panes: Panes }) {
  const { splitId, index, direction, rect } = divider
  const { change, stage } = panes
  const inRow = direction === 'row'
  const [dragging, setDragging] = React.useState(false)
  const last = React.useRef(0)
  const at = (event: React.PointerEvent) =>
    inRow ? event.clientX : event.clientY
  const move = (pixels: number) => {
    const room = stage.current?.getBoundingClientRect()
    const length = room ? lengthOf(divider, room) : 0
    if (!length) return
    const least = (inRow ? LEAST.width : LEAST.height) / length
    change((now) => ({
      ...now,
      tree: resizeSplit(now.tree, splitId, index, pixels / length, least),
    }))
  }
  const even = () =>
    change((now) => ({ ...now, tree: evenSplit(now.tree, splitId) }))
  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.metaKey || event.ctrlKey || event.altKey) return
    const by = event.shiftKey ? step * 4 : step
    if (event.key === 'Enter') even()
    else if (event.key === (inRow ? 'ArrowRight' : 'ArrowDown')) move(by)
    else if (event.key === (inRow ? 'ArrowLeft' : 'ArrowUp')) move(-by)
    // No further than leaves both their least room.
    else if (event.key === 'Home') move(-1e6)
    else if (event.key === 'End') move(1e6)
    else return
    event.preventDefault()
  }
  const stop = () => setDragging(false)
  const whereAcross = inRow
    ? (rect.x - divider.parent.x) / divider.parent.w
    : (rect.y - divider.parent.y) / divider.parent.h
  // reason: a separator that can be moved is a control, which these two rules don't know.
  /* eslint-disable jsx-a11y/no-noninteractive-element-interactions, jsx-a11y/no-noninteractive-tabindex */
  return (
    <div
      role="separator"
      aria-label="Between two panes"
      aria-orientation={inRow ? 'vertical' : 'horizontal'}
      aria-valuenow={Math.round(whereAcross * 100)}
      aria-valuemin={0}
      aria-valuemax={100}
      tabIndex={0}
      title="Drag to resize. Double-click for the same room each."
      style={box(rect)}
      onKeyDown={onKeyDown}
      onDoubleClick={even}
      onMouseDown={(event) => {
        // As with the lines in a page, the browser would drag what comes to lie here.
        event.preventDefault()
        event.currentTarget.focus()
      }}
      onPointerDown={(event) => {
        if (event.button !== 0) return
        event.currentTarget.setPointerCapture(event.pointerId)
        last.current = at(event)
        setDragging(true)
      }}
      onPointerMove={(event) => {
        if (!dragging) return
        // It counts from the line itself, so that it stays under the pointer.
        const lies = event.currentTarget.getBoundingClientRect()
        const middle = inRow
          ? lies.x + lies.width / 2
          : lies.y + lies.height / 2
        move(at(event) - middle)
      }}
      onPointerUp={stop}
      onPointerCancel={stop}
      onLostPointerCapture={stop}
      className={cn(
        'group/line absolute z-30 box-content touch-none outline-none select-none',
        inRow
          ? '-translate-x-1/2 cursor-col-resize px-1'
          : '-translate-y-1/2 cursor-row-resize py-1',
      )}
    >
      <div
        className={cn(
          'absolute bg-border-card',
          inRow
            ? 'inset-y-0 left-1/2 w-px -translate-x-1/2'
            : 'inset-x-0 top-1/2 h-px -translate-y-1/2',
        )}
      />
      <Grip up={!inRow} dragging={dragging} />
    </div>
  )
}

const half: Record<Edge, string> = {
  left: 'inset-y-0 left-0 w-1/2',
  right: 'inset-y-0 right-0 w-1/2',
  top: 'inset-x-0 top-0 h-1/2',
  bottom: 'inset-x-0 bottom-0 h-1/2',
}

/** Lies over a pane while something is dragged, and shows the half that it would get. */
function DropPlace({
  id,
  moves,
  panes,
}: {
  id: string
  /** The pane that is dragged, or null for a link. */
  moves: string | null
  panes: Panes
}) {
  const [edge, setEdge] = React.useState<Edge | null>(null)
  const placeAt = (event: React.DragEvent) => {
    const { left, top, width, height } =
      event.currentTarget.getBoundingClientRect()
    const nearest = edgeAt(
      { x: event.clientX - left, y: event.clientY - top },
      { width, height },
    )
    const room = panes.stage.current?.getBoundingClientRect()
    const place = { beside: id, ...atEdge(nearest) }
    if (moves === id) return null
    const { tree } = moves
      ? movedPane(panes.now, moves, place)
      : { tree: addPane(panes.now.tree, id, 'new', place.direction) }
    return room && fits(tree, room) ? { nearest, place } : null
  }
  return (
    <div
      className="absolute inset-0 z-40"
      onDragOver={(event) => {
        const found = placeAt(event)
        setEdge(found?.nearest ?? null)
        if (found) event.preventDefault()
      }}
      onDragLeave={() => setEdge(null)}
      onDrop={(event) => {
        const found = placeAt(event)
        if (!found) return
        event.preventDefault()
        const href = event.dataTransfer.getData(LINK)
        if (moves) panes.move(moves, found.place)
        else if (panes.pageAt(href))
          panes.openBeside(href, { place: found.place })
      }}
    >
      {edge ? (
        <div
          className={cn(
            'pointer-events-none absolute border-2 border-primary-line bg-primary-soft opacity-70',
            half[edge],
          )}
        />
      ) : null}
    </div>
  )
}
