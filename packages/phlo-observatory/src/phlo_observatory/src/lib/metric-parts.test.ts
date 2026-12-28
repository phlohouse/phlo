/** Checks that a draft metric is written as the project has metrics. */
import { expect, it } from 'vitest'
import { projectParts } from './metric-parts'

it('writes a draft the way the project has metrics', () => {
  expect(
    projectParts({
      dimensions: [
        { name: 'Placed', column: 'placed_at', kind: 'time', description: '' },
        { name: 'city', column: 'city', kind: 'string', description: 'Where.' },
      ],
      measures: [
        {
          name: 'Revenue',
          column: 'amount',
          aggregation: 'sum',
          description: 'What customers paid.',
        },
      ],
    }),
  ).toEqual({
    dimensions: [
      {
        name: 'placed',
        expr: 'placed_at',
        type: 'time',
        time_granularity: 'day',
      },
      { name: 'city', description: 'Where.' },
    ],
    measures: [{ name: 'revenue', agg: 'sum', expr: 'amount' }],
    metrics: [
      {
        name: 'revenue',
        type: 'simple',
        measure: 'revenue',
        description: 'What customers paid.',
      },
    ],
  })
})
