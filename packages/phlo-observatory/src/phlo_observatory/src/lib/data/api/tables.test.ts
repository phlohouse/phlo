/** Checks that a list for choosing from holds every table, however many there are. */
import { expect, it, vi } from 'vitest'
import { readAllTables } from './tables'
import type * as Client from './client'

const asked = vi.hoisted(() => vi.fn())
vi.mock('./client', async (original) => ({
  ...(await original<typeof Client>()),
  phloApi: asked,
}))

it('reads on until it has every table', async () => {
  const names = Array.from({ length: 2300 }, (_, index) => `t${index}`)
  asked.mockImplementation((path: string) => {
    const search = new URL(path, 'http://api').searchParams
    const offset = Number(search.get('offset') ?? 0)
    return Promise.resolve({
      matched: names.length,
      items: names.slice(offset, offset + Number(search.get('limit'))),
    })
  })
  expect(await readAllTables('prod')).toEqual(names)
  expect(asked).toHaveBeenCalledTimes(3)
})
