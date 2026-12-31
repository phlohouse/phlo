/** A graph on Home, for tests. */
import { newGraph } from './home-graphs'
import type { HomeGraph, HomeGraphView } from './data/api/home-graphs'

export const graphView = (
  metric: string,
  graph: Partial<HomeGraph>,
  more: Partial<HomeGraphView> = {},
): HomeGraphView => ({
  graph: { ...newGraph(metric, null), ...graph },
  label: metric,
  description: null,
  by_label: null,
  adds_up: true,
  days: graph.by ? 7 : 28,
  order: graph.by ? 'largest' : null,
  most: graph.by ? 5 : null,
  since: null,
  until: null,
  by_day: [],
  parts: [],
  steps: false,
  more: false,
  said: null,
  ...more,
})
