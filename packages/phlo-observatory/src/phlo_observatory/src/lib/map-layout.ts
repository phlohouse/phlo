/** Works out where each table and group on the map is drawn. */
import type { MapGroup, MapTable, TableMap } from './data/api/tables'

export type MapNode =
  | { id: string; kind: 'table'; table: MapTable }
  | { id: string; kind: 'group'; group: MapGroup }

export type Placed = MapNode & { x: number; y: number }

type Column = { heading: string; nodes: Array<MapNode> }

export const nodeHeight = 60
export const rowHeight = 80
export const columnGap = 44
export const headingHeight = 34
const narrowest = 172
const widest = 260

function nodes({
  tables,
  groups,
}: {
  tables: Array<MapTable>
  groups: Array<MapGroup>
}): Array<MapNode> {
  return [
    ...tables.map((table) => ({
      id: table.asset_id,
      kind: 'table' as const,
      table,
    })),
    ...groups.map((group) => ({ id: group.id, kind: 'group' as const, group })),
  ]
}

export function mapColumns(map: TableMap, everything: boolean): Array<Column> {
  const back = map.built_from.map((column, index) => ({
    heading: index === 0 ? 'Built from' : 'Before that',
    nodes: nodes(column),
  }))
  return [
    ...back.reverse(),
    {
      heading: 'You’re looking at',
      nodes: nodes({ tables: [map.centre], groups: [] }),
    },
    { heading: 'Uses it directly', nodes: nodes(map.direct) },
    ...(everything
      ? [{ heading: 'Further on', nodes: nodes(map.further) }]
      : []),
  ].filter((column) => column.nodes.length > 0)
}

/** Place the columns side by side, each in the middle of the tallest, in the width there is. */
export function layoutMap(columns: Array<Column>, available: number) {
  const gaps = columnGap * (columns.length - 1)
  const nodeWidth = Math.min(
    widest,
    Math.max(narrowest, Math.floor((available - gaps) / columns.length)),
  )
  const tallest = Math.max(...columns.map((column) => column.nodes.length))
  const placed = new Map<string, Placed>()
  const headings = columns.map((column, index) => {
    const x = index * (nodeWidth + columnGap)
    const top = ((tallest - column.nodes.length) * rowHeight) / 2
    column.nodes.forEach((node, row) =>
      placed.set(node.id, {
        ...node,
        x,
        y: headingHeight + top + row * rowHeight,
      }),
    )
    return { heading: column.heading, x }
  })
  return {
    placed,
    headings,
    nodeWidth,
    width: columns.length * nodeWidth + gaps,
    height: headingHeight + tallest * rowHeight - (rowHeight - nodeHeight),
  }
}

/** A line from the right side of one node to the left side of another. */
export function edgePath(from: Placed, to: Placed, nodeWidth: number) {
  const [x1, y1] = [from.x + nodeWidth, from.y + nodeHeight / 2]
  const [x2, y2] = [to.x, to.y + nodeHeight / 2]
  const middle = (x1 + x2) / 2
  return `M${x1} ${y1} C${middle} ${y1} ${middle} ${y2} ${x2} ${y2}`
}
