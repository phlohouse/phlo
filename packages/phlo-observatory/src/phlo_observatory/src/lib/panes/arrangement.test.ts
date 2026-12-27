/** Tests which pages are open beside each other, and where the next one goes. */
import { describe, expect, it } from 'vitest'
import {
  LEAST,
  MAIN,
  fits,
  movedPane,
  onePane,
  roomFor,
  withMain,
  withPane,
  withoutPane,
} from './arrangement'
import { layoutOf } from './geometry'
import { paneIds, paneTreeSchema, resizeSplit } from './tree'
import type { Arrangement } from './arrangement'
import type { Size } from './geometry'

/** Opens pages one after the other until there is no room for one more. */
function filled(stage: Size) {
  let now = onePane
  for (let count = 1; ; count += 1) {
    const place = roomFor(now, stage)
    if (!place) return now
    now = withPane(now, `p${count}`, `/runs?n=${count}`, place)
  }
}

const areaOf = (now: Arrangement) =>
  [...layoutOf(now.tree).panes.values()].reduce((sum, r) => sum + r.w * r.h, 0)

const row = { beside: MAIN, direction: 'row' } as const
const two = withPane(onePane, 'a', '/a', row)
const three = withPane(two, 'b', '/b', { beside: 'a', direction: 'row' })

describe('which pages are open', () => {
  it.each([
    ['a phone', { width: 390, height: 700 }, 1, 2],
    ['a laptop', { width: 1180, height: 880 }, 2, 6],
    ['a large screen', { width: 3580, height: 1420 }, 12, 40],
  ])('opens as many as %s has room for', (_, stage, least, most) => {
    const now = filled(stage)
    const count = paneIds(now.tree).length
    expect(count).toBeGreaterThanOrEqual(least)
    expect(count).toBeLessThanOrEqual(most)
    expect(count === 1 || fits(now.tree, stage, LEAST)).toBe(true)
    expect(areaOf(now)).toBeCloseTo(1)
    expect(paneTreeSchema.safeParse(now.tree).success).toBe(true)
  })

  it('puts the first two next to each other', () => {
    expect(roomFor(onePane, { width: 1180, height: 880 })).toEqual(row)
    expect(two).toMatchObject({ focused: 'a', hrefs: { a: '/a' } })
  })

  it('does not pile them up in one place while others have more room', () => {
    // Six in a row, and then as many again.
    let now = onePane
    const stage = { width: 3580, height: 1580 }
    for (let count = 1; count < 12; count += 1) {
      const place = roomFor(now, stage)
      if (!place) throw new Error('There is room.')
      now = withPane(now, `p${count}`, `/runs?n=${count}`, place)
    }
    const areas = [...layoutOf(now.tree).panes.values()].map(
      ({ w, h }) => w * h,
    )
    expect(Math.max(...areas) / Math.min(...areas)).toBeLessThan(2.1)
  })

  it('gives each in a row the same room', () => {
    const widths = [...layoutOf(three.tree).panes.values()].map(({ w }) => w)
    for (const width of widths) expect(width).toBeCloseTo(1 / 3)
  })

  it('closes one, and goes to the one before it', () => {
    const now = withoutPane(three, 'b')
    expect(paneIds(now.tree)).toEqual([MAIN, 'a'])
    expect(now.focused).toBe('a')
    expect(now.hrefs).toEqual({ a: '/a' })
    expect(withoutPane(now, 'a').tree).toEqual(onePane.tree)
    expect(withoutPane(now, MAIN)).toBe(now)
  })

  it('goes on with another page as the main one', () => {
    const now = withMain({ ...three, focused: 'b' }, 'a')
    expect(paneIds(now.tree)).toEqual([MAIN, 'b'])
    expect(now).toMatchObject({ focused: 'b', hrefs: { b: '/b' } })
  })

  it('moves one to an edge of another', () => {
    const now = movedPane(three, 'b', { ...row, before: true })
    expect(paneIds(now.tree)).toEqual(['b', MAIN, 'a'])
    expect(movedPane(three, 'b', { ...row, beside: 'b' })).toBe(three)
  })

  it('leaves both sides of a line enough room', () => {
    if (two.tree.type !== 'split') throw new Error('There are two panes.')
    const far = resizeSplit(two.tree, two.tree.id, 0, 5, 0.2)
    const { w } = layoutOf(far).panes.get('a') ?? { w: 0 }
    expect(w).toBeCloseTo(0.2)
  })
})
