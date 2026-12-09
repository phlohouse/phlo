// @vitest-environment jsdom
/** A source form is built from the installed package's fields and writes only after review. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SourceKindForm } from './source-kind-form'
import type * as SourcesModule from '@/lib/data/api/sources'
import type { SourceKind } from '@/lib/data/api/sources'
import { createSourceWorkflow } from '@/lib/data/api/sources'

vi.mock('@/lib/data/api/sources', async (original) => ({
  ...(await original<typeof SourcesModule>()),
  createSourceWorkflow: vi.fn(),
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
  fireEvent.click(screen.getByRole('button', { name: 'Review workflow files' }))
}
describe('installed source kind form', () => {
  it('renders the declared fields, hides secrets in review and writes only after confirmation', async () => {
    vi.mocked(createSourceWorkflow).mockResolvedValue({
      workflow_type: 'ingestion',
      provider: 'example',
      domain: 'lab',
      table: 'samples',
      files: ['workflows/ingestion/lab/samples.py'],
      next_steps: ['Review generated source'],
      validations: [],
    })
    render(<SourceKindForm kind={kind} onClose={() => {}} />)
    expect(screen.getByLabelText<HTMLInputElement>('Unique key').value).toBe(
      'id',
    )
    review()
    expect(createSourceWorkflow).not.toHaveBeenCalled()
    expect(screen.getByText('Review project changes')).toBeTruthy()
    expect(screen.queryByText('shh')).toBeNull()
    expect(screen.getByText('Set')).toBeTruthy()
    await userEvent.click(
      screen.getByRole('button', { name: 'Create workflow files' }),
    )
    expect(await screen.findByText('Workflow files created')).toBeTruthy()
    expect(createSourceWorkflow).toHaveBeenCalledWith({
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
    render(<SourceKindForm kind={kind} onClose={() => {}} />)
    fireEvent.change(screen.getByLabelText('Domain'), {
      target: { value: '../outside' },
    })
    fireEvent.change(screen.getByLabelText('Table name'), {
      target: { value: 'samples' },
    })
    fireEvent.submit(
      screen.getByRole('button', { name: 'Review workflow files' }),
    )
    expect(screen.getByRole('alert').textContent).toContain('domain')
    expect(screen.queryByText('Review project changes')).toBeNull()
  })
  it('shows authorization failures without claiming files were created', async () => {
    vi.mocked(createSourceWorkflow).mockRejectedValue(
      new Error('Your account does not have permission for this action.'),
    )
    render(<SourceKindForm kind={kind} onClose={() => {}} />)
    review()
    await userEvent.click(
      screen.getByRole('button', { name: 'Create workflow files' }),
    )
    expect((await screen.findByRole('alert')).textContent).toContain(
      'does not have permission',
    )
    expect(screen.queryByText('Workflow files created')).toBeNull()
  })
})
