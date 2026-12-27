/** Which pages are open beside each other, and what opening, closing and moving one does. */
import { z } from 'zod'
import { layoutOf } from './geometry'
import {
  addPane,
  leaf,
  paneIds,
  paneTreeSchema,
  removePane,
  renamePane,
} from './tree'
import type { Size } from './geometry'
import type { Direction, PaneTree } from './tree'

/** The pane that the browser's address and its Back button are about. It is always there. */
export const MAIN = 'main'

export type Arrangement = {
  tree: PaneTree
  /** The address of every pane but the main one. */
  hrefs: Record<string, string>
  /** The pane that someone works in. The menu and Ask phlo are about this one. */
  focused: string
  /** Shows the focused pane alone, and keeps the others. */
  alone: boolean
}

export type Place = { beside: string; direction: Direction; before?: boolean }

export const onePane: Arrangement = {
  tree: leaf(MAIN),
  hrefs: {},
  focused: MAIN,
  alone: false,
}

/** Smaller than this, a pane shows too little to be of use. */
export const LEAST: Size = { width: 400, height: 260 }
/** With this much room a page is comfortable to read. */
const GOOD: Size = { width: 560, height: 380 }

export function fits(tree: PaneTree, stage: Size, least = LEAST) {
  return [...layoutOf(tree).panes.values()].every(
    ({ w, h }) =>
      Math.round(w * stage.width) >= least.width &&
      Math.round(h * stage.height) >= least.height,
  )
}

/**
 * Where the next pane goes: beside what someone works in when that leaves room to read, and
 * is not already small next to another.
 */
export function roomFor(
  { tree, focused }: Arrangement,
  stage: Size,
): Place | null {
  const { panes } = layoutOf(tree)
  const area = (id: string) => {
    const pane = panes.get(id)
    return pane ? pane.w * pane.h : 0
  }
  const bySize = paneIds(tree).sort((a, b) => area(b) - area(a))
  const largest = area(bySize[0])
  const besides =
    area(focused) * 1.9 > largest
      ? [focused, ...bySize.filter((id) => id !== focused)]
      : bySize
  for (const least of [GOOD, LEAST])
    for (const beside of besides)
      for (const direction of ['row', 'column'] as const)
        if (fits(addPane(tree, beside, 'new', direction), stage, least))
          return { beside, direction }
  return null
}

export const withPane = (
  now: Arrangement,
  id: string,
  href: string,
  { beside, direction, before }: Place,
): Arrangement => ({
  tree: addPane(now.tree, beside, id, direction, before),
  hrefs: { ...now.hrefs, [id]: href },
  focused: id,
  alone: false,
})

/** The pane before the one that goes, or else the one after it. */
function nextTo(tree: PaneTree, id: string) {
  const ids = paneIds(tree)
  const at = ids.indexOf(id)
  return ids.at(at - 1 >= 0 ? at - 1 : at + 1) ?? MAIN
}

/** Takes away any pane but the main one. */
export function withoutPane(now: Arrangement, id: string): Arrangement {
  const tree = id === MAIN ? null : removePane(now.tree, id)
  if (!tree) return now
  const { [id]: _, ...hrefs } = now.hrefs
  return {
    tree,
    hrefs,
    focused: now.focused === id ? nextTo(now.tree, id) : now.focused,
    alone: now.alone && paneIds(tree).length > 1,
  }
}

/** Closes the main pane: the page of another one becomes the main page, where it is. */
export function withMain(now: Arrangement, from: string): Arrangement {
  const without = removePane(now.tree, MAIN)
  if (!without || !(from in now.hrefs)) return now
  const { [from]: _, ...hrefs } = now.hrefs
  const tree = renamePane(without, from, MAIN)
  return {
    tree,
    hrefs,
    focused: now.focused in hrefs ? now.focused : MAIN,
    alone: now.alone && paneIds(tree).length > 1,
  }
}

/** Moves a pane to an edge of another. */
export function movedPane(
  now: Arrangement,
  id: string,
  { beside, direction, before }: Place,
): Arrangement {
  const without = id === beside ? null : removePane(now.tree, id)
  if (!without) return now
  return {
    ...now,
    tree: addPane(without, beside, id, direction, before),
    focused: id,
  }
}

const keptSchema = z
  .object({
    tree: paneTreeSchema,
    hrefs: z.record(z.string(), z.string().regex(/^\/(?!\/)/)),
    focused: z.string(),
    alone: z.boolean(),
  })
  .refine(({ tree, hrefs, focused }) => {
    const ids = paneIds(tree)
    const known = new Set([MAIN, ...Object.keys(hrefs)])
    return (
      ids.length === known.size &&
      ids.every((id) => known.has(id)) &&
      known.has(focused)
    )
  })

const keyFor = (owner: string) => `phlo-panes:${owner}`

/** What was open in this browser tab before it was loaded again. */
export function keptArrangement(owner: string): Arrangement | null {
  try {
    const kept = window.sessionStorage.getItem(keyFor(owner))
    return kept ? (keptSchema.safeParse(JSON.parse(kept)).data ?? null) : null
  } catch {
    return null
  }
}

export function keepArrangement(owner: string, now: Arrangement) {
  try {
    if (now.tree.type === 'pane')
      window.sessionStorage.removeItem(keyFor(owner))
    else window.sessionStorage.setItem(keyFor(owner), JSON.stringify(now))
  } catch {
    // Full or switched off: it then lasts until the page is loaded again.
  }
}
