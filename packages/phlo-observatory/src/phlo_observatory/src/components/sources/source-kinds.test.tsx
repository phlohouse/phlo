// @vitest-environment jsdom
/** Source options are exactly what installed packages declare, with no placeholders. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SourceKindPicker } from './source-kinds'
import type { SourceKind } from '@/lib/data/api/sources'

afterEach(cleanup)
const kind = (id: string, flow: SourceKind['flow']): SourceKind => ({
  id,
  package: `pkg-${id}`,
  label: `Kind ${id}`,
  description: `${id} source`,
  flow,
  provider: flow === 'fields' ? 'example' : null,
  fields: [],
})
describe('source kind picker', () => {
  it('shows one enabled option per installed kind and nothing else', async () => {
    const onUpload = vi.fn()
    render(
      <SourceKindPicker
        kinds={{
          state: 'available',
          data: {
            items: [kind('upload', 'file-upload'), kind('rest', 'fields')],
          },
        }}
        onUpload={onUpload}
      />,
    )
    const options = screen.getAllByRole('button')
    expect(options.map((option) => option.textContent)).toEqual([
      expect.stringContaining('Kind upload'),
      expect.stringContaining('Kind rest'),
    ])
    expect(options.every((option) => !option.hasAttribute('disabled'))).toBe(
      true,
    )
    expect(screen.queryByText(/not available/i)).toBeNull()
    await userEvent.click(options[0])
    expect(onUpload).toHaveBeenCalledOnce()
    await userEvent.click(options[1])
    expect(screen.getByRole('heading', { name: 'Kind rest' })).toBeTruthy()
  })
  it('says how to add a package when none is installed', () => {
    render(
      <SourceKindPicker
        kinds={{ state: 'available', data: { items: [] } }}
        onUpload={() => {}}
      />,
    )
    expect(screen.queryAllByRole('button')).toEqual([])
    expect(screen.getByText(/phlo plugin search ingestion/)).toBeTruthy()
  })
  it('reports an unreadable list instead of guessing', () => {
    render(
      <SourceKindPicker
        kinds={{ state: 'unavailable', error: 'Phlo API is unavailable.' }}
        onUpload={() => {}}
      />,
    )
    expect(screen.getByRole('alert').textContent).toContain(
      'Phlo API is unavailable.',
    )
  })
})
