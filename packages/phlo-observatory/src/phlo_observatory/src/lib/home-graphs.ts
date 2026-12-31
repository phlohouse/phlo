/** What the graphs on Home are called, and where one goes when someone moves it. */
import { counted, sentence } from './words'
import { dimensionName, metricWords } from './home-day'
import type { HomeGraph, HomeGraphView } from './data/api/home-graphs'
import type { SemanticCatalog } from './data/api/semantic'

export const newGraph = (metric: string, by: string | null): HomeGraph => ({
  metric,
  by,
  title: null,
  days: null,
  order: null,
  most: null,
  share: false,
})

/** Those by day are in a row above what was loaded, and the others below it. */
export const isDaily = ({ by }: Pick<HomeGraph, 'by'>) => by === null

/** "Revenue by city, 7 days" */
export function graphTitle({
  graph,
  label,
  by_label,
  days,
}: Pick<HomeGraphView, 'graph' | 'label' | 'by_label' | 'days'>) {
  if (graph.title) return graph.title
  const metric = label ?? graph.metric
  if (!graph.by) return metric
  const by = dimensionName(graph.by, by_label).toLowerCase()
  return [`${metric} by ${by}`, days ? counted(days, 'day') : '']
    .filter(Boolean)
    .join(', ')
}

/** "The 5 largest", where there are more than are shown. */
export function shownWords({
  more,
  most,
  order,
}: Pick<HomeGraphView, 'more' | 'most' | 'order'>) {
  if (!more || !most) return null
  return order === 'name' ? `The first ${most}` : `The ${most} ${order}`
}

/** How to write the numbers of a graph. */
export function valueWords({
  graph,
  by_day,
  parts,
}: Pick<HomeGraphView, 'graph' | 'by_day' | 'parts'>) {
  const words = metricWords({ days: graph.by ? parts : by_day })
  if (!graph.share) return words
  return (value: number) =>
    `${value.toLocaleString('en-GB', { maximumFractionDigits: value < 10 ? 1 : 0 })}%`
}

/** "Highest 13.07 at 0, lowest 6.10 at 14" */
export function rangeWords(view: HomeGraphView) {
  const known = view.parts.flatMap(({ name, value }) =>
    value === null ? [] : [{ name, value }],
  )
  if (known.length < 2) return ''
  const words = valueWords(view)
  const [first, ...rest] = known
  const high = rest.reduce((a, b) => (b.value > a.value ? b : a), first)
  const low = rest.reduce((a, b) => (b.value < a.value ? b : a), first)
  return `Highest ${words(high.value)} at ${high.name}, lowest ${words(low.value)} at ${low.name}`
}

/** A few of the names under the bars: the first, the last and some between. */
export function stepNames(parts: HomeGraphView['parts']) {
  const last = parts.length - 1
  if (last < 1) return parts.map(({ name }) => ({ at: 0, label: name }))
  const every = Math.ceil(last / 4)
  const between = parts.flatMap(({ name }, index) =>
    index && index % every === 0 && last - index >= every / 2
      ? [{ at: index / parts.length, label: name }]
      : [],
  )
  return [
    { at: 0, label: parts[0].name },
    ...between,
    { at: 1, label: parts[last].name },
  ]
}

export type Way = { graph: HomeGraph; label: string }

/** Every metric that Home can show, with the ways to show it. */
export function waysToShow(catalog: SemanticCatalog) {
  const dimensions = new Map(catalog.dimensions.map((one) => [one.name, one]))
  return catalog.metrics.flatMap((metric) => {
    const own = metric.dimensions.flatMap((name) => dimensions.get(name) ?? [])
    const daily = own.some(
      ({ type, time_granularity: grain }) =>
        type === 'time' && [null, 'hour', 'day'].includes(grain),
    )
    const ways: Array<Way> = [
      ...(daily
        ? [{ graph: newGraph(metric.name, null), label: 'Each day' }]
        : []),
      ...own
        .filter(({ type }) => type === 'categorical')
        .map(({ name, label }) => ({
          graph: newGraph(metric.name, name),
          label: sentence(`by ${dimensionName(name, label).toLowerCase()}`),
        })),
    ]
    return ways.length
      ? [{ name: metric.name, label: metric.label ?? metric.name, ways }]
      : []
  })
}

export type Placed = {
  /** Stays the same while someone moves or changes it. */
  id: number
  graph: HomeGraph
}
/** Beside which graph something is dropped. Null is after all others. */
export type Spot = { id: number; after: boolean } | null

/** The graphs with this one at a spot. It leaves the place that it had. */
export function putAt<T extends Placed>(
  graphs: Array<T>,
  one: T,
  spot: Spot,
): Array<T> {
  if (spot?.id === one.id) return graphs
  const others = graphs.filter(({ id }) => id !== one.id)
  const beside = spot ? others.findIndex(({ id }) => id === spot.id) : -1
  const at = beside < 0 ? others.length : beside + (spot?.after ? 1 : 0)
  return [...others.slice(0, at), one, ...others.slice(at)]
}

/** One place earlier or later among those that show in the same row. Null at either end. */
export function moved<T extends Placed>(
  graphs: Array<T>,
  id: number,
  by: -1 | 1,
): Array<T> | null {
  const one = graphs.find((graph) => graph.id === id)
  if (!one) return null
  const row = graphs.filter(
    ({ graph }) => isDaily(graph) === isDaily(one.graph),
  )
  const beside = row.at(row.indexOf(one) + by)
  if (!beside || row.indexOf(one) + by < 0) return null
  return putAt(graphs, one, { id: beside.id, after: by > 0 })
}
