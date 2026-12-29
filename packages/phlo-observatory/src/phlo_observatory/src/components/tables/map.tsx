/** Draws what one table is built from and what is built from it. */
import * as React from 'react'
import { FileIcon, LayersIcon } from 'lucide-react'
import { NO_DOMAIN } from '@/lib/domains'
import { edgePath, layoutMap, mapColumns, nodeHeight } from '@/lib/map-layout'
import { updatedWords } from '@/lib/table-words'
import { cn } from '@/lib/utils'
import { counted, number, tableName } from '@/lib/words'
import { KindMark } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import type { MapNode, Placed } from '@/lib/map-layout'
import type { MapGroup, MapTable, TableMap } from '@/lib/data/api/tables'

export function groupName(group: MapGroup) {
  if (group.kind === 'domain') return group.domain ?? NO_DOMAIN
  if (group.kind === 'domains') return 'Other domains'
  if (group.kind === 'files') return 'Exported files'
  if (group.kind === 'reports') return 'Reports'
  return `${number(group.count)} more`
}

const groupWords = (group: MapGroup) =>
  group.kind === 'more'
    ? 'Used less often'
    : group.kind === 'reports' || group.kind === 'files'
      ? `${number(group.count)} of them`
      : counted(group.count, 'table')

/** How a table on the map is doing, or how much it is used when that is well. */
function tableWords(table: MapTable, zone: string, now: string) {
  if (!table.state) return 'From outside'
  if (table.kind === 'file')
    return `File, ${updatedWords({ ...table, state: table.state }, zone, now)}`
  return [
    ...(table.domain === NO_DOMAIN ? [] : [table.domain]),
    table.state !== 'up_to_date' || !table.uses
      ? updatedWords({ ...table, state: table.state }, zone, now)
      : `used ${counted(table.uses, 'time')}`,
  ].join(', ')
}

function NodeLabel({ node }: { node: MapNode }) {
  if (node.kind === 'group')
    return (
      <>
        <LayersIcon className="size-3.5 shrink-0 text-muted-foreground" />
        <span className="truncate text-[13px]">{groupName(node.group)}</span>
      </>
    )
  return (
    <>
      {node.table.layer || node.table.kind === 'file' ? (
        <KindMark kind={node.table.kind} layer={node.table.layer} size="lg" />
      ) : node.table.inside ? null : (
        <FileIcon className="size-3.5 shrink-0 text-muted-foreground" />
      )}
      <span className="truncate font-mono text-xs">{tableName(node.id)}</span>
    </>
  )
}

function Node({
  node,
  width,
  centre,
  picked,
  zone,
  now,
  onPick,
}: {
  node: Placed
  width: number
  centre: boolean
  picked: boolean
  zone: string
  now: string
  onPick: () => void
}) {
  const wrong =
    node.kind === 'table' &&
    (node.table.state === 'stopped' || node.table.state === 'late')
  return (
    <Button
      variant="bare"
      aria-pressed={picked}
      title={node.kind === 'table' ? node.id : undefined}
      onClick={onPick}
      style={{ left: node.x, top: node.y, width, height: nodeHeight }}
      className={cn(
        'absolute flex-col items-stretch justify-center gap-1 rounded-[10px] border border-border px-3 text-left text-foreground outline-none hover:border-border-strong focus-visible:ring-3 focus-visible:ring-primary-soft',
        node.kind === 'group' ? 'bg-raised' : 'bg-card',
        centre && 'bg-primary-soft',
        (picked || centre) && 'border-primary',
        picked && 'ring-1 ring-primary',
      )}
    >
      <span className="flex min-w-0 items-center gap-2">
        <NodeLabel node={node} />
      </span>
      <span
        className={cn(
          'truncate text-xs text-muted-foreground',
          wrong && 'text-bad-text',
        )}
      >
        {node.kind === 'group'
          ? groupWords(node.group)
          : tableWords(node.table, zone, now)}
      </span>
    </Button>
  )
}

/** The width there is to draw in. The server does not know it. */
function useWidth(ref: React.RefObject<HTMLElement | null>, first: number) {
  const [width, setWidth] = React.useState(first)
  React.useEffect(() => {
    if (!ref.current) return
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(entry.contentRect.width)
    })
    observer.observe(ref.current)
    return () => observer.disconnect()
  }, [ref])
  return width
}

export function MapDrawing({
  map,
  everything,
  picked,
  zone,
  onPick,
}: {
  map: TableMap
  everything: boolean
  picked: string
  zone: string
  onPick: (id: string) => void
}) {
  const frame = React.useRef<HTMLDivElement>(null)
  const available = useWidth(frame, 884)
  const { placed, headings, nodeWidth, width, height } = layoutMap(
    mapColumns(map, everything),
    available,
  )
  const lines = map.edges.flatMap((edge) => {
    const [from, to] = [placed.get(edge.source), placed.get(edge.target)]
    // A line back to a table drawn further left would cross everything between.
    if (!from || !to || from.x >= to.x) return []
    return {
      key: `${edge.source}>${edge.target}`,
      path: edgePath(from, to, nodeWidth),
      on: edge.source === picked || edge.target === picked,
    }
  })
  return (
    <div
      ref={frame}
      role="region"
      aria-label={`What ${tableName(map.centre.asset_id)} is built from and what uses it`}
      tabIndex={0}
      className="overflow-x-auto pb-2 outline-none focus-visible:ring-3 focus-visible:ring-primary-soft"
    >
      <div className="relative" style={{ width, height: height + 4 }}>
        {headings.map(({ heading, x }) => (
          <div
            key={`${heading}:${x}`}
            className="absolute top-0 text-xs text-muted-foreground"
            style={{ left: x, width: nodeWidth }}
          >
            {heading}
          </div>
        ))}
        <svg
          aria-hidden
          width={width}
          height={height}
          className="absolute inset-0"
          fill="none"
        >
          {[...lines]
            .sort((a, b) => Number(a.on) - Number(b.on))
            .map((line) => (
              <path
                key={line.key}
                d={line.path}
                className={line.on ? 'stroke-primary' : 'stroke-border-strong'}
                strokeWidth={line.on ? 1.75 : 1}
              />
            ))}
        </svg>
        {[...placed.values()].map((node) => (
          <Node
            key={node.id}
            node={node}
            width={nodeWidth}
            centre={node.id === map.centre.asset_id}
            picked={node.id === picked}
            zone={zone}
            now={map.observed_at}
            onPick={() => onPick(node.id)}
          />
        ))}
      </div>
    </div>
  )
}
