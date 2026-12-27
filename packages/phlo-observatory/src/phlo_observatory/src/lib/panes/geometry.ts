/** Where each pane of a layout lies, as parts of the room that all of them share. */
import type { Direction, PaneTree } from './tree'

export type Rect = { x: number; y: number; w: number; h: number }
export type Size = { width: number; height: number }

/** The line between two panes, or between two groups of them. */
export type Divider = {
  splitId: string
  index: number
  direction: Direction
  rect: Rect
  /** The room of the split that it belongs to. */
  parent: Rect
}

export function layoutOf(
  tree: PaneTree,
  whole: Rect = { x: 0, y: 0, w: 1, h: 1 },
) {
  const panes = new Map<string, Rect>()
  const dividers: Array<Divider> = []
  const walk = (node: PaneTree, box: Rect) => {
    if (node.type === 'pane') {
      panes.set(node.id, box)
      return
    }
    const { id: splitId, direction, sizes } = node
    const inRow = direction === 'row'
    let from = 0
    node.children.forEach((child, index) => {
      const size = sizes[index]
      walk(
        child,
        inRow
          ? { ...box, x: box.x + from * box.w, w: size * box.w }
          : { ...box, y: box.y + from * box.h, h: size * box.h },
      )
      from += size
      if (index === node.children.length - 1) return
      dividers.push({
        splitId,
        index,
        direction,
        parent: box,
        rect: inRow
          ? { ...box, x: box.x + from * box.w, w: 0 }
          : { ...box, y: box.y + from * box.h, h: 0 },
      })
    })
  }
  walk(tree, whole)
  return { panes, dividers }
}

/** How long the split of a line is on the screen, in the direction that the line moves. */
export const lengthOf = ({ direction, parent }: Divider, stage: Size) =>
  direction === 'row' ? parent.w * stage.width : parent.h * stage.height

export type Edge = 'left' | 'right' | 'top' | 'bottom'

/** The edge of a box that a point in it is nearest to. */
export function edgeAt(point: { x: number; y: number }, box: Size): Edge {
  const x = point.x / box.width - 0.5
  const y = point.y / box.height - 0.5
  if (Math.abs(x) >= Math.abs(y)) return x < 0 ? 'left' : 'right'
  return y < 0 ? 'top' : 'bottom'
}

/** What splitting a pane at one of its edges means. */
export const atEdge = (edge: Edge) => ({
  direction:
    edge === 'left' || edge === 'right'
      ? ('row' as const)
      : ('column' as const),
  before: edge === 'left' || edge === 'top',
})
