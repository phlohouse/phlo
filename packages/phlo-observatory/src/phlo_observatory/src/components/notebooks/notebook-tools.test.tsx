// @vitest-environment jsdom
/** Exercises the catalog browser, the kernel menu and the new-notebook dialog. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CatalogBrowser } from './catalog-browser'
import { KernelMenu } from './kernel-menu'
import { NewNotebookDialog } from './new-notebook'

const { objects, readable, kernels, control } = vi.hoisted(() => ({
  objects: vi.fn(),
  readable: vi.fn(),
  kernels: vi.fn(),
  control: vi.fn(),
}))
vi.mock('@/lib/data/api/catalog', () => ({
  getCatalogObjects: objects,
  getReadable: readable,
}))
vi.mock('@/lib/data/api/notebooks', () => ({
  listKernels: kernels,
  controlKernel: control,
}))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const column = (name: string, data_type: string) => ({
  name,
  kind: 'column',
  data_type,
  nullable: true,
})

describe('tables beside a notebook', () => {
  it('opens a table to its columns and reads it in a new cell', async () => {
    readable.mockResolvedValue({
      schemas: [{ name: 'market', tables: ['trials', 'share'] }],
      known: [],
      truncated: false,
    })
    objects.mockResolvedValue({
      state: 'available',
      page: {
        env: 'prod',
        nessie_ref: 'main',
        catalog: 'lake',
        schema_name: 'market',
        table: 'trials',
        items: [column('_phlo_row_id', 'varchar'), column('nct_id', 'bigint')],
        next_offset: null,
      },
    })
    const onQuery = vi.fn()
    render(<CatalogBrowser env="prod" onQuery={onQuery} />)
    await userEvent.click(await screen.findByRole('button', { name: 'trials' }))
    expect(await screen.findByText('nct_id')).toBeTruthy()
    expect(screen.getByText('Whole number')).toBeTruthy()
    expect(screen.queryByText('_phlo_row_id')).toBeNull()
    await userEvent.click(screen.getByRole('button', { name: /1 more column/ }))
    expect(screen.getByText('_phlo_row_id')).toBeTruthy()
    await userEvent.click(
      screen.getByRole('button', { name: 'Read it in a new cell' }),
    )
    expect(onQuery).toHaveBeenCalledWith(
      expect.objectContaining({ sql: 'market.trials' }),
    )
  })

  it('says when the tables cannot be read and tries again', async () => {
    readable.mockRejectedValueOnce(new Error('Not reachable'))
    readable.mockResolvedValue({ schemas: [], known: [], truncated: false })
    render(<CatalogBrowser env="prod" onQuery={vi.fn()} />)
    await userEvent.click(
      await screen.findByRole('button', { name: 'Try again' }),
    )
    await waitFor(() => expect(readable).toHaveBeenCalledTimes(2))
  })
})

describe('kernel menu', () => {
  const handlers = () => ({
    onStart: vi.fn(),
    onRestart: vi.fn(),
    onInterrupt: vi.fn(),
    onStop: vi.fn(),
  })

  it('starts a stopped kernel and lists the other running kernels', async () => {
    kernels.mockResolvedValue({
      state: 'ok',
      data: [
        {
          id: 'k2',
          env: 'prod',
          path: 'qc/release.ipynb',
          status: 'idle',
          execution_count: 3,
        },
      ],
    })
    control.mockResolvedValue({ state: 'ok', data: null })
    const on = handlers()
    render(<KernelMenu env="prod" phase="off" kernelId={null} {...on} />)
    await userEvent.click(
      screen.getByRole('button', { name: 'Kernel: Python 3 · stopped' }),
    )
    await userEvent.click(
      await screen.findByRole('menuitem', { name: /Start kernel/ }),
    )
    expect(on.onStart).toHaveBeenCalled()
    await userEvent.click(
      screen.getByRole('button', { name: 'Kernel: Python 3 · stopped' }),
    )
    await userEvent.click(
      await screen.findByRole('menuitem', {
        name: 'Stop the kernel for qc/release.ipynb',
      }),
    )
    await waitFor(() =>
      expect(control).toHaveBeenCalledWith({
        data: { env: 'prod', kernel: 'k2', action: 'stop' },
      }),
    )
  })

  it('offers interrupt while busy and explains when kernels are off', async () => {
    kernels.mockResolvedValue({ state: 'ok', data: [] })
    const on = handlers()
    render(<KernelMenu env="prod" phase="busy" kernelId="k1" {...on} />)
    await userEvent.click(
      screen.getByRole('button', { name: 'Kernel: Python 3 · busy' }),
    )
    await userEvent.click(
      await screen.findByRole('menuitem', { name: /Interrupt/ }),
    )
    expect(on.onInterrupt).toHaveBeenCalled()

    cleanup()
    render(
      <KernelMenu
        env="prod"
        phase="disabled"
        kernelId={null}
        blocked="Add them with: phlo services add notebooks"
        {...handlers()}
      />,
    )
    await userEvent.click(
      screen.getByRole('button', { name: 'Kernel: Kernels off' }),
    )
    expect(await screen.findByText(/phlo services add notebooks/)).toBeTruthy()
    expect(kernels).toHaveBeenCalledTimes(1)
  })
})

describe('new notebook dialog', () => {
  it('creates a notebook at the folder and name given', async () => {
    const onCreate = vi.fn().mockResolvedValue(null)
    const onOpenChange = vi.fn()
    render(
      <NewNotebookDialog
        open
        onOpenChange={onOpenChange}
        folders={['market']}
        onCreate={onCreate}
      />,
    )
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Notebook name' }),
      'Q1 review',
    )
    await userEvent.type(
      screen.getByRole('combobox', { name: 'Folder' }),
      'market',
    )
    expect(screen.getByText(/notebooks\/market\//)).toBeTruthy()
    await userEvent.click(
      screen.getByRole('button', { name: 'Create notebook' }),
    )
    expect(onCreate).toHaveBeenCalledTimes(1)
    expect(onCreate.mock.calls[0][0]).toMatch(/^market\/.+\.ipynb$/)
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false))
  })

  it('keeps the dialog open with the reason when the file already exists', async () => {
    const onCreate = vi
      .fn()
      .mockResolvedValue('A notebook with that name exists.')
    const onOpenChange = vi.fn()
    render(
      <NewNotebookDialog
        open
        onOpenChange={onOpenChange}
        folders={[]}
        onCreate={onCreate}
      />,
    )
    await userEvent.type(
      screen.getByRole('textbox', { name: 'Notebook name' }),
      'trials',
    )
    await userEvent.click(
      screen.getByRole('button', { name: 'Create notebook' }),
    )
    expect((await screen.findByRole('alert')).textContent).toBe(
      'A notebook with that name exists.',
    )
    expect(onOpenChange).not.toHaveBeenCalled()
  })
})
