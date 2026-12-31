/** Checks what Home's graphs are called, and where one goes when it is moved. */
import { describe, expect, it } from 'vitest'
import {
  graphTitle,
  moved,
  newGraph,
  putAt,
  rangeWords,
  shownWords,
  stepNames,
  valueWords,
  waysToShow,
} from './home-graphs'
import { graphView } from './home-graphs.fixture'
import type { SemanticCatalog } from './data/api/semantic'

const parts = (...values: Array<number | null>) =>
  values.map((value, index) => ({ name: String(index), value }))

describe('words', () => {
  it('calls a graph by what it shows, or as someone said', () => {
    const view = graphView('Revenue', { by: 'customers__home_city' })
    expect(graphTitle(view)).toBe('Revenue by home city, 7 days')
    expect(graphTitle({ ...view, days: null })).toBe('Revenue by home city')
    expect(graphTitle(graphView('Revenue', {}))).toBe('Revenue')
    expect(graphTitle(graphView('Revenue', { title: 'Sales' }))).toBe('Sales')
  })

  it('says so when there are more parts than it shows', () => {
    expect(shownWords({ more: true, most: 5, order: 'largest' })).toBe(
      'The 5 largest',
    )
    expect(shownWords({ more: true, most: 3, order: 'name' })).toBe(
      'The first 3',
    )
    expect(shownWords({ more: false, most: 5, order: 'largest' })).toBeNull()
  })

  it('writes shares as percentages', () => {
    const view = graphView('Orders', { by: 'city', share: true })
    expect(valueWords(view)(72.4)).toBe('72%')
    expect(valueWords(view)(3.21)).toBe('3.2%')
  })

  it('names the highest and the lowest step, and a few under the bars', () => {
    const hours = graphView(
      'Glucose',
      { by: 'hour' },
      {
        parts: parts(
          ...Array.from({ length: 24 }, (_, hour) =>
            hour === 3 ? null : hour + 0.5,
          ),
        ),
      },
    )
    expect(rangeWords(hours)).toBe('Highest 23.50 at 23, lowest 0.50 at 0')
    expect(stepNames(hours.parts).map(({ label }) => label)).toEqual([
      '0',
      '6',
      '12',
      '18',
      '23',
    ])
  })
})

describe('moving', () => {
  const graphs = [
    { id: 1, graph: newGraph('revenue', null) },
    { id: 2, graph: newGraph('revenue', 'city') },
    { id: 3, graph: newGraph('orders', null) },
  ]
  const ids = (list: Array<{ id: number }> | null) => list?.map(({ id }) => id)

  it('puts one beside another, or last', () => {
    expect(ids(putAt(graphs, graphs[2], { id: 1, after: false }))).toEqual([
      3, 1, 2,
    ])
    const more = { id: 4, graph: newGraph('orders', 'city') }
    expect(ids(putAt(graphs, more, { id: 2, after: true }))).toEqual([
      1, 2, 4, 3,
    ])
    expect(ids(putAt(graphs, graphs[0], null))).toEqual([2, 3, 1])
    expect(putAt(graphs, graphs[0], { id: 1, after: true })).toBe(graphs)
  })

  it('steps over those that show elsewhere', () => {
    expect(ids(moved(graphs, 3, -1))).toEqual([3, 1, 2])
    expect(ids(moved(graphs, 1, 1))).toEqual([2, 3, 1])
    expect(moved(graphs, 1, -1)).toBeNull()
    expect(moved(graphs, 2, 1)).toBeNull()
  })
})

it('offers each metric by day and by what splits it', () => {
  const dimension = { model: 'm', label: null, description: null }
  const catalog = {
    metrics: [
      { name: 'revenue', label: 'Revenue', dimensions: ['id', 'on', 'city'] },
      { name: 'stock', label: null, dimensions: ['month'] },
    ],
    dimensions: [
      { ...dimension, name: 'id', type: 'entity', time_granularity: null },
      { ...dimension, name: 'on', type: 'time', time_granularity: 'day' },
      {
        ...dimension,
        name: 'city',
        type: 'categorical',
        time_granularity: null,
      },
      { ...dimension, name: 'month', type: 'time', time_granularity: 'month' },
    ],
  } as unknown as SemanticCatalog
  const [revenue, ...others] = waysToShow(catalog)
  expect(others).toEqual([])
  expect(revenue.ways.map(({ label }) => label)).toEqual([
    'Each day',
    'By city',
  ])
})
