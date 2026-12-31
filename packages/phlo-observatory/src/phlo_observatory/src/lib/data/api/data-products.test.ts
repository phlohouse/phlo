/** Product declarations keep draft identity separate from data product publication and SQL execution. */
import { describe, expect, it } from 'vitest'
import { groupState, productInputSchema, productQuery } from './data-products'
import type { DataProduct } from './data-products'

const input = {
  env: 'sandbox',
  product_id: 'batch-record-cgt04',
  name: 'CGT-04 batch record',
  purpose: 'Synthetic fixture release evidence.',
  owner: 'QC Analytics',
  classifications: ['internal'],
  member_table_ids: ['gold.batch_release_metrics', 'silver.qc_results'],
}
describe('data product boundaries', () => {
  it('is published once every one of its tables is', () => {
    const member = (state: string | null) =>
      ({
        table_id: 'gold.one',
        canonical: { publication_state: state },
        reason: null,
      }) as DataProduct['members'][number]
    const state = (...members: DataProduct['members']) =>
      groupState({ status: 'draft', members })
    expect(state(member('published'), member('draft'))).toBe('Draft')
    expect(state(member('published'), member('published'))).toBe('Published')
    expect(state()).toBe('Draft')
    expect(
      groupState({ status: 'archived', members: [member('published')] }),
    ).toBe('Archived')
  })

  it('accepts distinct members and rejects publication/access fields and duplicate membership', () => {
    expect(productInputSchema.parse(input)).toEqual(input)
    expect(
      productInputSchema.safeParse({ ...input, publication_state: 'published' })
        .success,
    ).toBe(false)
    expect(
      productInputSchema.safeParse({ ...input, grants: ['aster-bio'] }).success,
    ).toBe(false)
    expect(
      productInputSchema.safeParse({
        ...input,
        member_table_ids: ['gold.one', 'gold.one'],
      }).success,
    ).toBe(false)
    expect(
      productInputSchema.safeParse({ ...input, member_table_ids: [] }).success,
    ).toBe(false)
    expect(
      productInputSchema.safeParse({ ...input, product_id: '../outside' })
        .success,
    ).toBe(false)
  })
  it('quotes each actual relation identifier and builds a bounded query without executing it', () => {
    expect(productQuery('gold.batch_release_metrics')).toBe(
      'SELECT * FROM "gold"."batch_release_metrics" LIMIT 100',
    )
    expect(productQuery('gold.odd"table')).toBe(
      'SELECT * FROM "gold"."odd""table" LIMIT 100',
    )
  })
})
