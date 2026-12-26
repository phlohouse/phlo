// @vitest-environment jsdom
/** A draft product requires real inventory selections and review before any write. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  createDataProduct,
  updateDataProduct,
} from '@/lib/data/api/data-products'
import { NewProduct } from './new-product'
import type * as ProductsModule from '@/lib/data/api/data-products'
import type { ListedTable } from '@/lib/data/api/tables'

vi.mock('@/lib/data/api/data-products', async (original) => ({
  ...(await original<typeof ProductsModule>()),
  createDataProduct: vi.fn(),
  updateDataProduct: vi.fn(),
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})
const tables = [
  {
    asset_id: 'gold/batch_release_metrics',
    relation: 'gold.batch_release_metrics',
  },
] as Array<ListedTable>
describe('new product review', () => {
  it('edits the existing version and preserves selections when returning from review', async () => {
    const product: ProductsModule.DataProduct = {
      product_id: 'batch-record',
      env: 'sandbox',
      name: 'Batch record',
      purpose: 'Original purpose',
      owner: 'Old owner',
      classifications: ['internal'],
      member_dataset_ids: ['gold.batch_release_metrics'],
      version: 4,
      status: 'draft',
      created_at: '',
      updated_at: '',
      members: [],
      sharing_status: 'unavailable',
      sharing_reason: 'Draft only',
    }
    vi.mocked(updateDataProduct).mockResolvedValue({
      ...product,
      version: 5,
      owner: 'New owner',
    })
    const saved = vi.fn()
    render(
      <NewProduct
        env="sandbox"
        product={product}
        tables={tables}
        onCancel={() => {}}
        onCreated={saved}
      />,
    )
    expect(
      screen.getByLabelText<HTMLInputElement>('Short name for addresses')
        .disabled,
    ).toBe(true)
    fireEvent.change(screen.getByLabelText('Owner'), {
      target: { value: 'New owner' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    fireEvent.click(screen.getByRole('button', { name: 'Go back' }))
    expect(screen.getByLabelText<HTMLInputElement>('Owner').value).toBe(
      'New owner',
    )
    expect(
      screen
        .getByRole('checkbox', { name: 'gold.batch_release_metrics' })
        .getAttribute('aria-checked'),
    ).toBe('true')
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(updateDataProduct).toHaveBeenCalledWith({
      data: {
        env: 'sandbox',
        product_id: 'batch-record',
        name: 'Batch record',
        purpose: 'Original purpose',
        owner: 'New owner',
        classifications: ['internal'],
        member_dataset_ids: ['gold.batch_release_metrics'],
        expected_version: 4,
      },
    })
    expect(saved).toHaveBeenCalledWith(expect.objectContaining({ version: 5 }))
    expect(createDataProduct).not.toHaveBeenCalled()
  })
  it('uses actual relation selections and leaves authorization failure visible without creating a product', async () => {
    const created = vi.fn()
    vi.mocked(createDataProduct).mockRejectedValue(
      new Error('Your account does not have permission for this action.'),
    )
    render(
      <NewProduct
        env="sandbox"
        tables={tables}
        onCancel={() => {}}
        onCreated={created}
      />,
    )
    for (const [label, value] of [
      ['Name', 'Batch record'],
      ['Short name for addresses', 'batch-record'],
      ['Owner', 'QC Analytics'],
      ['Data class', 'internal'],
      ['What it is for', 'Synthetic fixture scope.'],
    ])
      fireEvent.change(screen.getByLabelText(label), { target: { value } })
    fireEvent.click(
      screen.getByRole('checkbox', { name: 'gold.batch_release_metrics' }),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(createDataProduct).not.toHaveBeenCalled()
    expect(
      screen.getByRole('heading', { name: 'Check it before you save it' }),
    ).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect((await screen.findByRole('alert')).textContent).toContain(
      'does not have permission',
    )
    expect(created).not.toHaveBeenCalled()
    expect(createDataProduct).toHaveBeenCalledWith({
      data: {
        env: 'sandbox',
        product_id: 'batch-record',
        name: 'Batch record',
        purpose: 'Synthetic fixture scope.',
        owner: 'QC Analytics',
        classifications: ['internal'],
        member_dataset_ids: ['gold.batch_release_metrics'],
      },
    })
  })
  it('disables review when no actual asset relations exist', () => {
    render(
      <NewProduct
        env="sandbox"
        tables={[]}
        onCancel={() => {}}
        onCreated={() => {}}
      />,
    )
    expect(
      screen.getByRole<HTMLButtonElement>('button', { name: 'Continue' })
        .disabled,
    ).toBe(true)
  })

  it('says beside each field what to do about it', () => {
    render(
      <NewProduct
        env="sandbox"
        tables={tables}
        onCancel={() => {}}
        onCreated={() => {}}
      />,
    )
    fireEvent.change(screen.getByLabelText('Short name for addresses'), {
      target: { value: 'Daily Sales' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
    expect(screen.getByText(/Use small letters, numbers/)).toBeTruthy()
    expect(screen.getByText('Say who looks after it.')).toBeTruthy()
    expect(screen.getByText(/Choose at least one table/)).toBeTruthy()
    expect(document.body.textContent).not.toContain('product_id')
    expect(createDataProduct).not.toHaveBeenCalled()
  })
})
