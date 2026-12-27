/** How panes are laid out: a tree of rows and columns, with a page at the end of each branch. */
import { z } from 'zod'

export type Direction = 'row' | 'column'
export type PaneLeaf = { type: 'pane'; id: string }
export type PaneSplit = {
  type: 'split'
  id: string
  direction: Direction
  children: Array<PaneTree>
  /** The part of the room that each child has. Together they are 1. */
  sizes: Array<number>
}
export type PaneTree = PaneLeaf | PaneSplit

export const leaf = (id: string): PaneLeaf => ({ type: 'pane', id })

const evenly = (count: number) => Array.from({ length: count }, () => 1 / count)

const isEven = (sizes: Array<number>) =>
  sizes.every((size) => Math.abs(size - 1 / sizes.length) < 0.001)

export function paneIds(tree: PaneTree): Array<string> {
  return tree.type === 'pane' ? [tree.id] : tree.children.flatMap(paneIds)
}

/** Changes the first node from the top that `change` has something else for. */
function mapTree(
  tree: PaneTree,
  change: (node: PaneTree) => PaneTree,
): PaneTree {
  const next = change(tree)
  if (next.type === 'pane' || next !== tree) return next
  return {
    ...tree,
    children: tree.children.map((child) => mapTree(child, change)),
  }
}

const isPane = (node: PaneTree, id: string) =>
  node.type === 'pane' && node.id === id

function parentOf(tree: PaneTree, id: string): PaneSplit | null {
  if (tree.type === 'pane') return null
  if (tree.children.some((child) => isPane(child, id))) return tree
  for (const child of tree.children) {
    const found = parentOf(child, id)
    if (found) return found
  }
  return null
}

/** A name for a new pane or split. It only has to differ from the others in this tab. */
export const newName = () => Math.random().toString(36).slice(2, 10)

const splitOf = (
  direction: Direction,
  children: Array<PaneTree>,
): PaneSplit => ({
  type: 'split',
  id: newName(),
  direction,
  children,
  sizes: evenly(children.length),
})

/**
 * Puts a pane beside or below another. Panes that share the room evenly go on doing so, and
 * a layout that someone dragged keeps its sizes: only the pane next to the new one gives way.
 */
export function addPane(
  tree: PaneTree,
  besideId: string,
  newId: string,
  direction: Direction,
  before = false,
): PaneTree {
  const parent = parentOf(tree, besideId)
  if (parent?.direction !== direction)
    return mapTree(tree, (node) =>
      isPane(node, besideId)
        ? splitOf(direction, before ? [leaf(newId), node] : [node, leaf(newId)])
        : node,
    )
  return mapTree(tree, (node) => {
    if (node !== parent) return node
    const at = parent.children.findIndex((child) => isPane(child, besideId))
    const to = before ? at : at + 1
    const children = parent.children.toSpliced(to, 0, leaf(newId))
    if (isEven(parent.sizes))
      return { ...parent, children, sizes: evenly(children.length) }
    const half = parent.sizes[at] / 2
    const sizes = parent.sizes.with(at, half).toSpliced(to, 0, half)
    return { ...parent, children, sizes }
  })
}

/** Takes a pane away. The others get its room, each as much as it already has. */
export function removePane(tree: PaneTree, id: string): PaneTree | null {
  if (tree.type === 'pane') return tree.id === id ? null : tree
  const left = tree.children.flatMap((child, index) => {
    const next = removePane(child, id)
    return next ? [{ child: next, size: tree.sizes[index] }] : []
  })
  if (left.length < 2) return left.at(0)?.child ?? null
  const total = left.reduce((sum, { size }) => sum + size, 0)
  // A row in a row, which taking something away can leave, is one row.
  const flat = left.flatMap(({ child, size }) =>
    child.type === 'split' && child.direction === tree.direction
      ? child.children.map((inner, index) => ({
          child: inner,
          size: (size / total) * child.sizes[index],
        }))
      : [{ child, size: size / total }],
  )
  return {
    ...tree,
    children: flat.map(({ child }) => child),
    sizes: flat.map(({ size }) => size),
  }
}

export const renamePane = (tree: PaneTree, id: string, to: string) =>
  mapTree(tree, (node) => (isPane(node, id) ? leaf(to) : node))

/** Moves the line after a child. `by` and `least` are parts of the whole split. */
export function resizeSplit(
  tree: PaneTree,
  splitId: string,
  index: number,
  by: number,
  least: number,
): PaneTree {
  return mapTree(tree, (node) => {
    if (node.type !== 'split' || node.id !== splitId) return node
    if (index < 0 || index + 1 >= node.sizes.length) return node
    const both = node.sizes[index] + node.sizes[index + 1]
    const small = Math.min(least, both / 2)
    const first = Math.min(
      both - small,
      Math.max(small, node.sizes[index] + by),
    )
    return {
      ...node,
      sizes: node.sizes.with(index, first).with(index + 1, both - first),
    }
  })
}

/** Gives every child of a split the same room again. */
export const evenSplit = (tree: PaneTree, splitId: string) =>
  mapTree(tree, (node) =>
    node.type === 'split' && node.id === splitId
      ? { ...node, sizes: evenly(node.children.length) }
      : node,
  )

export const paneTreeSchema: z.ZodType<PaneTree> = z.lazy(() =>
  z.union([
    z.object({ type: z.literal('pane'), id: z.string().min(1) }),
    z
      .object({
        type: z.literal('split'),
        id: z.string(),
        direction: z.enum(['row', 'column']),
        children: z.array(paneTreeSchema).min(2),
        sizes: z.array(z.number().positive().max(1)),
      })
      .refine(({ children, sizes }) => children.length === sizes.length),
  ]),
)
