/** Checks that a page for loading a file is there only when a package can take one. */
import { isNotFound } from '@tanstack/react-router'
import { beforeEach, expect, it, vi } from 'vitest'
import { lacks, offers, readSourceKinds, requireKind } from './source-kinds'
import type * as SourcesApi from '@/lib/data/api/sources'

const api = vi.hoisted(() => ({ kinds: vi.fn() }))
vi.mock('@/lib/data/api/sources', async (original) => ({
  ...(await original<typeof SourcesApi>()),
  getSourceKinds: api.kinds,
}))
const answer = (...flows: Array<string>) =>
  api.kinds.mockResolvedValue({ items: flows.map((flow) => ({ flow })) })
beforeEach(() => vi.resetAllMocks())

it('gives the page with the package, whichever that is', async () => {
  answer('fields', 'csv-table')
  await expect(requireKind('csv-table')).resolves.toBeUndefined()
  expect(offers(await readSourceKinds(), 'file-upload')).toBe(false)
})

it('leads nowhere without a package', async () => {
  answer('fields')
  const refused = await requireKind('csv-table').catch((error) => error)
  expect(isNotFound(refused)).toBe(true)
})

it('does not guess while nothing answers', async () => {
  api.kinds.mockRejectedValue(new Error('away'))
  await expect(requireKind('csv-table')).resolves.toBeUndefined()
  const kinds = await readSourceKinds()
  expect([offers(kinds, 'csv-table'), lacks(kinds, 'csv-table')]).toEqual([
    false,
    false,
  ])
})
