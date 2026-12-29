/** Checks that the map keeps its order and never puts two tables in one place. */
import { describe, expect, it } from 'vitest'
import { layoutMap, mapColumns, nodeHeight } from './map-layout'
import { onMap, tableMap } from './table.fixture'

const map = tableMap({
  built_from: [
    { tables: [onMap({ asset_id: 'near' })], groups: [] },
    { tables: [onMap({ asset_id: 'far' })], groups: [] },
  ],
  direct: {
    tables: ['a', 'b', 'c'].map((asset_id) => onMap({ asset_id })),
    groups: [{ id: 'g', kind: 'more', domain: null, count: 90, names: [] }],
  },
  further: { tables: [onMap({ asset_id: 'last' })], groups: [] },
})

describe('the map', () => {
  it('runs from the first source to the last use, leaving out what is empty', () => {
    expect(mapColumns(map, true).map(({ heading }) => heading)).toEqual([
      'Before that',
      'Built from',
      'You’re looking at',
      'Uses it directly',
      'Further on',
    ])
    expect(mapColumns(map, false)).toHaveLength(4)
    expect(mapColumns(tableMap(), true)).toHaveLength(1)
  })

  it('places every table once, without overlap, however narrow the page', () => {
    const { placed, width, nodeWidth } = layoutMap(mapColumns(map, true), 300)
    expect(placed.size).toBe(8)
    const nodes = [...placed.values()]
    for (const a of nodes)
      for (const b of nodes)
        if (a !== b && a.x === b.x)
          expect(Math.abs(a.y - b.y)).toBeGreaterThanOrEqual(nodeHeight)
    expect(Math.max(...nodes.map(({ x }) => x)) + nodeWidth).toBe(width)
  })
})
