// The words that metrics and their parts are shown with.

import { describe, expect, it } from 'vitest'
import { definitionsText } from './semantic-text'

describe('definitions as semantic/*.yml has them', () => {
  it('puts quotes only where YAML would read something else', () => {
    expect(
      definitionsText({
        dimensions: [],
        measures: [{ name: 'units', expr: 'sum: units', description: '' }],
        metrics: [
          { name: 'per_order', label: 'Units per order', format: '0.0' },
          { name: 'on', label: 'no', format: null },
        ],
      }),
    ).toBe(
      [
        'measures:',
        '  - name: units',
        '    expr: "sum: units"',
        'metrics:',
        '  - name: per_order',
        '    label: Units per order',
        '    format: "0.0"',
        '  - name: "on"',
        '    label: "no"',
      ].join('\n'),
    )
  })
})
