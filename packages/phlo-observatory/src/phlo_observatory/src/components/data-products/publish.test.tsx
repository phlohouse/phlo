// @vitest-environment jsdom
/** Someone sees what each table has and lacks, and publishes all of them with one button. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { PublishButton } from './publish'
import type { Publishing } from '@/lib/data/api/data-products'

const { getPublishing, publishDataProduct } = vi.hoisted(() => ({
  getPublishing: vi.fn(),
  publishDataProduct: vi.fn(),
}))
vi.mock('@/lib/data/api/data-products', () => ({
  getPublishing,
  publishDataProduct,
}))
vi.mock('@/components/phlo/action-availability', () => ({
  useActionPermission: () => ({ allowed: true, reason: null }),
}))

const found = (
  state: Publishing['state'],
  tables: Array<Partial<Publishing['tables'][number]>> = [{}],
  review_required = false,
): Publishing => ({
  env: 'sandbox',
  product_id: 'shop',
  state,
  review_required,
  tables: tables.map((table) => ({
    table_id: 'raw.orders',
    state,
    has: ['It has an owner.'],
    lacks: [],
    ...table,
  })),
})

const onChanged = vi.fn()
const open = (declared = false) => {
  render(
    <PublishButton
      env="sandbox"
      id="shop"
      name="Shop sales"
      version={declared ? null : 3}
      declared={declared}
      onChanged={onChanged}
    />,
  )
  fireEvent.click(screen.getByRole('button', { name: 'Publish' }))
}

describe('publishing a data product', () => {
  beforeEach(() => vi.clearAllMocks())
  afterEach(cleanup)

  it('publishes the version that was on the page', async () => {
    getPublishing.mockResolvedValue(found('ready'))
    publishDataProduct.mockResolvedValue(found('published'))
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Publish it' }))

    expect(await screen.findByText('All of it is published.')).toBeTruthy()
    expect(publishDataProduct).toHaveBeenCalledWith({
      data: {
        env: 'sandbox',
        id: 'shop',
        declared: false,
        expected_version: 3,
      },
    })
    expect(onChanged).toHaveBeenCalledOnce()
    expect(screen.queryByRole('button', { name: 'Publish it' })).toBeNull()
  })

  it('says what a table lacks, and publishes nothing', async () => {
    getPublishing.mockResolvedValue(
      found('blocked', [
        { state: 'ready' },
        { table_id: 'gold.sales', lacks: ['It has no owner.'], has: [] },
      ]),
    )
    open(true)

    expect(await screen.findByText('It has no owner.')).toBeTruthy()
    expect(
      screen.getByText('1 table lacks something, so nothing is published yet.'),
    ).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Publish it' })).toBeNull()
  })

  it('puts it up for review where the project asks for one', async () => {
    getPublishing.mockResolvedValue(found('ready', [{}], true))
    publishDataProduct.mockResolvedValue(found('review', [{}], true))
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Publish it' }))

    expect(await screen.findByText(/It is up for review/)).toBeTruthy()
  })

  it('says why it could not be done', async () => {
    getPublishing.mockResolvedValue(found('ready'))
    publishDataProduct.mockRejectedValue(new Error('It changed.'))
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Publish it' }))

    expect(await screen.findByText('It changed.')).toBeTruthy()
    expect(onChanged).not.toHaveBeenCalled()
  })
})
