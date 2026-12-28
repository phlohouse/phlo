/** A draft metric, written the way semantic/*.yml has metrics. */
import type { MetricDefinition } from './data/api/metrics'

/** The column, where the name alone does not say it. */
const from = (name: string, column: string): Part =>
  name === column ? {} : { expr: column }
const about = (description: string): Part =>
  description ? { description } : {}

type Part = Record<string, string>

export function projectParts({
  dimensions,
  measures,
}: Pick<MetricDefinition, 'dimensions' | 'measures'>): Record<
  'dimensions' | 'measures' | 'metrics',
  Array<Part>
> {
  return {
    dimensions: dimensions.map(({ name, column, kind, description }) => ({
      name: name.toLowerCase(),
      ...from(name.toLowerCase(), column),
      ...(kind === 'time' ? { type: 'time', time_granularity: 'day' } : {}),
      ...about(description),
    })),
    measures: measures.map(({ name, column, aggregation }) => ({
      name: name.toLowerCase(),
      agg: aggregation,
      // Without a column a count counts every row, also those where it is empty.
      expr: column,
    })),
    metrics: measures.map(({ name, description }) => ({
      name: name.toLowerCase(),
      type: 'simple',
      measure: name.toLowerCase(),
      ...about(description),
    })),
  }
}
