/** Source inventory uses each API's real selectors, including env-only job discovery. */
import { describe, expect, it, vi } from 'vitest'
import { createSourceWorkflow, getSourceKinds, getSources } from './sources'
import { phloApi } from './client'

vi.mock('@tanstack/react-start', () => ({
  createServerFn: () => ({
    inputValidator: () => ({ handler: (fn: unknown) => fn }),
    handler: (fn: unknown) => fn,
  }),
}))
vi.mock('./client', async () => {
  const { z } = await import('zod')
  return {
    environmentSchema: z.string(),
    phloApi: vi.fn(),
    optionalRead: async (request: Promise<unknown>) => ({
      state: 'available',
      data: await request,
    }),
  }
})
describe('source discovery request selectors', () => {
  it('uses paged source discovery and env-only bounded job discovery', async () => {
    vi.mocked(phloApi).mockResolvedValue({
      env: 'sandbox',
      items: [],
      next_cursor: null,
    })
    const result = await getSources({ data: { env: 'sandbox' } })
    expect(result.env).toBe('sandbox')
    expect(vi.mocked(phloApi).mock.calls.map(([path]) => path)).toEqual([
      'api/v1/sources?env=sandbox&limit=100',
      'api/v1/jobs?env=sandbox',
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
