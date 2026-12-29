/** Sources preserve exact asset identity and reject secrets or code in authoring inputs. */
import { describe, expect, it } from 'vitest'
import { sourceJobIds, sourcePipelineInputSchema } from './sources'

const input = {
  contribution_id: 'example.rest',
  provider: 'example',
  values: {
    domain: 'lab',
    table_name: 'samples',
    unique_key: 'sample_id',
    api_base_url: 'https://example.org/api',
    fields: ['sample_id:str', 'result:float?'],
  },
}
describe('source authoring inputs', () => {
  it('accepts declared values and rejects unsafe target names or unbounded values', () => {
    expect(sourcePipelineInputSchema.parse(input)).toEqual(input)
    for (const values of [
      { ...input.values, domain: '../outside' },
      { ...input.values, table_name: 'Samples' },
      { ...input.values, unique_key: undefined },
      { ...input.values, note: 'x'.repeat(2001) },
      { ...input.values, nested: { a: 1 } },
    ])
      expect(
        sourcePipelineInputSchema.safeParse({ ...input, values }).success,
      ).toBe(false)
    expect(
      sourcePipelineInputSchema.safeParse({ ...input, extra: true }).success,
    ).toBe(false)
  })
  it('matches every key segment when linking registered sources to pipelines', () => {
    const source = {
      id: 'bronze/samples',
      key: ['bronze', 'samples'],
      description: null,
      compute_kind: null,
      relation: null,
      last_materialization_at: null,
      loaded_at: null,
      domain: null,
      domain_said: false,
      last_run_id: null,
    }
    const base = {
      name: 'Nightly',
      named: false,
      described: false,
      repository_name: 'repo',
      description: null,
      domains: [],
      owners: [],
      source: null,
      feeds_batch_release: false,
      turned_off: [],
    }
    expect(
      sourceJobIds(source, [
        { ...base, id: 'correct', selected_assets: [['bronze', 'samples']] },
        {
          ...base,
          id: 'wrong_layer',
          selected_assets: [['silver', 'samples']],
        },
        {
          ...base,
          id: 'wrong_depth',
          selected_assets: [['bronze', 'samples', 'extra']],
        },
      ]),
    ).toEqual(['correct'])
  })
})
