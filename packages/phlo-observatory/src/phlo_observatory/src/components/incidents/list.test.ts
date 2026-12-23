/** Narrowing the list of incidents. */
import { describe, expect, it } from 'vitest'
import { NOBODY, applyFilters } from './list'
import type { IncidentRecord } from '@/lib/data/api/incidents'

const incident = (id: string, over: Partial<IncidentRecord>) =>
  ({
    id,
    title: id,
    asset_id: 'gold/orders',
    asset_ids: [],
    layers: ['gold'],
    kind: 'check_failed',
    severity: 'high',
    owner: null,
    ...over,
  }) as IncidentRecord

const items = [
  incident('late', { severity: 'low', owner: 'sales' }),
  incident('empty', { asset_ids: ['raw/payments'], layers: ['raw'] }),
]
const ids = (filters: Parameters<typeof applyFilters>[1]) =>
  applyFilters(items, filters).map(({ id }) => id)

describe('incident filters', () => {
  it('finds words in the title and in every table of an incident', () => {
    expect(ids({ q: 'PAY' })).toEqual(['empty'])
    expect(ids({ q: 'late' })).toEqual(['late'])
    expect(ids({})).toEqual(['late', 'empty'])
  })

  it('narrows by all that was chosen, and by nobody owning it', () => {
    expect(ids({ owner: NOBODY })).toEqual(['empty'])
    expect(ids({ severity: 'low', layer: 'gold' })).toEqual(['late'])
    expect(ids({ severity: 'low', layer: 'raw' })).toEqual([])
  })
})
