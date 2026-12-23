// @vitest-environment jsdom
/** Exercises putting a question and its SQL into a new or an existing notebook. */
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { AddToNotebook, fileStem } from './add-to-notebook'

const { list, get, save, navigate } = vi.hoisted(() => ({
  list: vi.fn(),
  get: vi.fn(),
  save: vi.fn(),
  navigate: vi.fn(),
}))
vi.mock('@tanstack/react-router', () => ({ useNavigate: () => navigate }))
vi.mock('@/lib/data/api/notebooks', () => ({
  listNotebooks: list,
  getNotebook: get,
  saveNotebook: save,
}))
beforeEach(() => list.mockResolvedValue(['who-buys-most.ipynb']))
afterEach(() => {
  cleanup()
  vi.clearAllMocks()
})

const query = { title: 'Who buys most?', sql: 'select 1' }
const open = (onClose = vi.fn()) => {
  render(<AddToNotebook env="prod" query={query} onClose={onClose} />)
  return onClose
}
const add = () => screen.findByRole('button', { name: 'Add it' })

describe('adding a query to a notebook', () => {
  it('turns a question into a file name', () => {
    expect(fileStem('  Which customer has the MOST orders? ')).toBe(
      'which-customer-has-the-most-orders',
    )
    expect(fileStem('???')).toBe('questions')
  })

  it('starts a new notebook under a name that is free, and opens it', async () => {
    save.mockResolvedValue({ state: 'saved' })
    const onClose = open()
    const name = await screen.findByLabelText<HTMLInputElement>('Its name')
    await waitFor(() => expect(name.value).toBe('who-buys-most-2'))
    await userEvent.click(await add())
    await waitFor(() => expect(navigate).toHaveBeenCalled())
    expect(get).not.toHaveBeenCalled()
    const { data } = save.mock.calls[0][0]
    expect(data).toMatchObject({
      path: 'who-buys-most-2.ipynb',
      expected_digest: null,
      cells: [
        { kind: 'markdown', source: '# Who buys most?' },
        { kind: 'sql', source: 'select 1' },
      ],
    })
    expect(onClose).toHaveBeenCalled()
  })

  it('refuses a name that is taken and says when the save was refused', async () => {
    save.mockResolvedValue({ state: 'conflict' })
    const onClose = open()
    const name = await screen.findByLabelText<HTMLInputElement>('Its name')
    await waitFor(() => expect(name.value).toBe('who-buys-most-2'))
    await userEvent.type(name, '{Backspace}{Backspace}')
    expect(screen.getByText(/notebook with that name already/)).toBeTruthy()
    expect((await add()).hasAttribute('disabled')).toBe(true)
    await userEvent.type(name, '-3')
    await userEvent.click(await add())
    expect(await screen.findByText(/changed that notebook/)).toBeTruthy()
    expect(onClose).not.toHaveBeenCalled()
  })
})
