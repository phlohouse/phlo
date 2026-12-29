/** Source inventory uses each API's real selectors, including env-only job discovery. */
import { describe, expect, it, vi } from 'vitest'
import { createSourceWorkflow, getSourceKinds, getSources } from './sources'
import { phloApi } from './client'

const tables = vi.hoisted(() =>
  vi.fn(() => Promise.resolve([] as Array<object>)),
)
vi.mock('@tanstack/react-start', () => ({
  createServerFn: () => ({
    validator: () => ({ handler: (fn: unknown) => fn }),
    handler: (fn: unknown) => fn,
  }),
}))
vi.mock('./tables', async (original) => ({
  ...(await original()),
  readAllTables: tables,
}))
vi.mock('./client', async () => {
  const { z } = await import('zod')
  return {
    environmentSchema: z.string(),
    query: (given: Record<string, string | number | undefined>) =>
      new URLSearchParams(
        Object.entries(given).flatMap(([name, value]) =>
          value === undefined ? [] : [[name, String(value)]],
        ),
      ),
    phloApi: vi.fn(),
    optionalRead: async (request: Promise<unknown>) => ({
      state: 'available',
      data: await request,
    }),
  }
})
describe('source discovery request selectors', () => {
  it('reads every page of sources, and the jobs by their environment only', async () => {
    vi.mocked(phloApi).mockImplementation((path: string) =>
      Promise.resolve({
        env: 'sandbox',
        items: [],
        next_cursor: path.endsWith('limit=100') ? 'more' : null,
      }),
    )
    const result = await getSources({ data: { env: 'sandbox' } })
    expect(result.env).toBe('sandbox')
    expect(vi.mocked(phloApi).mock.calls.map(([path]) => path)).toEqual([
      'api/v1/sources?env=sandbox&limit=100',
      'api/v1/jobs?env=sandbox',
      'api/v1/sources?env=sandbox&limit=100&cursor=more',
    ])
  })
  it('says when a source loaded by its table, like the page of the table', async () => {
    const went_back = '2026-12-24T09:00:00Z'
    const source = { last_materialization_at: went_back }
    vi.mocked(phloApi).mockResolvedValue({
      env: 'sandbox',
      items: [
        { ...source, id: 'orders' },
        { ...source, id: 'new' },
        { ...source, id: 'not_a_table' },
      ],
      next_cursor: null,
    })
    const loaded = '2026-12-20T09:00:00Z'
    tables.mockResolvedValueOnce([
      { asset_id: 'orders', updated_at: loaded },
      { asset_id: 'new', updated_at: null },
    ])
    const { items } = await getSources({ data: { env: 'sandbox' } })
    expect(items.map((item) => item.loaded_at)).toEqual([
      loaded,
      null,
      went_back,
    ])
  })
  it('reads source options from the installed packages, not a fixed list', async () => {
    vi.mocked(phloApi).mockReset()
    vi.mocked(phloApi).mockResolvedValue({ items: [] })
    expect(await getSourceKinds()).toEqual({ items: [] })
    expect(vi.mocked(phloApi).mock.calls.map(([path]) => path)).toEqual([
      'api/v1/authoring/source-kinds',
    ])
  })
  it('validates only the files the provider names', async () => {
    vi.mocked(phloApi).mockReset()
    vi.mocked(phloApi).mockImplementation((path: string) =>
      Promise.resolve(
        path === 'api/v1/authoring/workflows'
          ? {
              workflow_type: 'ingestion',
              provider: 'example',
              domain: 'lab',
              table: 'samples',
              files: [
                'workflows/ingestion/lab/samples.py',
                'tests/test_samples.py',
              ],
              next_steps: [],
              metadata: {
                validate: {
                  schemas: [],
                  workflows: ['workflows/ingestion/lab/samples.py'],
                },
              },
            }
          : { valid: true, errors: [] },
      ),
    )
    const result = await createSourceWorkflow({
      data: {
        contribution_id: 'example.rest',
        provider: 'example',
        values: { domain: 'lab', table_name: 'samples', unique_key: 'id' },
      },
    })
    expect(result.validations.map((item) => item.file)).toEqual([
      'workflows/ingestion/lab/samples.py',
    ])
    expect(vi.mocked(phloApi).mock.calls.map(([path]) => path)).toEqual([
      'api/v1/authoring/workflows',
      'api/v1/authoring/workflows/validate',
    ])
  })
})
