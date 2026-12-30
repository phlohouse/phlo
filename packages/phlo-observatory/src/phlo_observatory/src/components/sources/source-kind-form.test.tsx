// @vitest-environment jsdom
/** A source form is built from the installed package's fields and writes only after review. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSourcePipeline } from '@/lib/data/api/sources'
import { SourceKindForm } from './source-kind-form'
import type * as SourcesModule from '@/lib/data/api/sources'
import type { SourceKind } from '@/lib/data/api/sources'

vi.mock('@/lib/data/api/sources', async (original) => ({
  ...(await original<typeof SourcesModule>()),
  createSourcePipeline: vi.fn(),
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})
const field = (
  name: string,
  label: string,
  extra: Partial<SourceKind['fields'][number]> = {},
) => ({
  name,
  label,
  field_type: 'text' as const,
  required: true,
  description: null,
  default: null,
  options: [],
  secret: false,
  ...extra,
})
const kind: SourceKind = {
  id: 'example.replication',
  package: 'phlo-example',
  label: 'Example replication',
  description: 'Replicate example streams.',
  flow: 'fields',
  page: null,
  next: null,
  provider: 'example',
  fields: [
    field('domain', 'Domain'),
    field('table_name', 'Table name'),
    field('unique_key', 'Unique key', { default: 'id' }),
    field('token', 'Token', { required: false, secret: true }),
    field('mode', 'Mode', {
      field_type: 'select',
      options: ['incremental', 'full-refresh'],
      default: 'incremental',
    }),
    field('columns', 'Columns', { field_type: 'fields', required: false }),
  ],
}
function review() {
  for (const [label, value] of [
    ['Domain', 'lab'],
    ['Table name', 'samples'],
    ['Token (optional)', 'shh'],
    ['Columns (optional)', 'id:str, result:float?'],
  ])
    fireEvent.change(screen.getByLabelText(label), { target: { value } })
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
}
describe('installed source kind form', () => {
  it('renders the declared fields, hides secrets in review and writes only after confirmation', async () => {
    vi.mocked(createSourcePipeline).mockResolvedValue({
      pipeline_type: 'ingestion',
      provider: 'example',
      domain: 'lab',
      table: 'samples',
      files: ['domains/lab/ingest/samples.py'],
      next_steps: ['Review generated source'],
      validations: [],
    })
    render(<SourceKindForm kind={kind} />)
    expect(screen.getByLabelText<HTMLInputElement>('Unique key').value).toBe(
      'id',
    )
    review()
    expect(createSourcePipeline).not.toHaveBeenCalled()
    expect(
      screen.getByText('Check it before phlo writes the files'),
    ).toBeTruthy()
    expect(screen.queryByText('shh')).toBeNull()
    expect(screen.getByText('Set')).toBeTruthy()
    await userEvent.click(
      screen.getByRole('button', { name: 'Write the files' }),
    )
    expect(await screen.findByText('The files are written')).toBeTruthy()
    expect(createSourcePipeline).toHaveBeenCalledWith({
      data: {
        contribution_id: 'example.replication',
        provider: 'example',
        values: {
          domain: 'lab',
          table_name: 'samples',
          unique_key: 'id',
          token: 'shh',
          mode: 'incremental',
          columns: ['id:str', 'result:float?'],
        },
      },
    })
  })
  it('rejects unsafe target names before review', () => {
    render(<SourceKindForm kind={kind} />)
    fireEvent.change(screen.getByLabelText('Domain'), {
      target: { value: '../outside' },
    })
    fireEvent.change(screen.getByLabelText('Table name'), {
      target: { value: 'samples' },
    })
    fireEvent.submit(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByRole('alert').textContent).toContain('domain')
    expect(
      screen.queryByText('Check it before phlo writes the files'),
    ).toBeNull()
  })
  it('shows authorization failures without claiming files were created', async () => {
    vi.mocked(createSourcePipeline).mockRejectedValue(
      new Error('Your account does not have permission for this action.'),
    )
    render(<SourceKindForm kind={kind} />)
    review()
    await userEvent.click(
      screen.getByRole('button', { name: 'Write the files' }),
    )
    expect((await screen.findByRole('alert')).textContent).toContain(
      'does not have permission',
    )
    expect(screen.queryByText('The files are written')).toBeNull()
  })
})
