// @vitest-environment jsdom
/** Source options are exactly what installed packages declare, with no placeholders. */
import { cleanup, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { InstalledExtensions } from '@/lib/added-pages'
import { SourceKindPicker } from './source-kinds'
import type { InstalledExtension } from '@/lib/data/api/extensions'
import type { SourceKind } from '@/lib/data/api/sources'

vi.mock('@tanstack/react-router', () => ({
  Link: ({ to, children }: { to: string; children: string }) => (
    <a href={to}>{children}</a>
  ),
  useRouter: () => ({ invalidate: vi.fn() }),
}))

afterEach(cleanup)
const kind = (id: string, flow: SourceKind['flow']): SourceKind => ({
  id,
  package: `pkg-${id}`,
  label: `Kind ${id}`,
  description: `${id} source`,
  flow,
  page: null,
  next: null,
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
    const list = screen.getByRole('list', { name: 'Kinds of source' })
    const options = within(list).getAllByRole('button')
    expect(options.map((option) => option.textContent)).toEqual([
      'Kind upload',
      'Kind rest',
    ])
    // Where to get the kinds that are not here.
    expect(screen.getByRole('link', { name: 'Tools' })).toBeTruthy()
    await userEvent.click(screen.getByRole('button', { name: 'Choose a file' }))
    expect(onUpload).toHaveBeenCalledExactlyOnceWith(
      kind('upload', 'file-upload'),
    )
    await userEvent.click(options[1])
    expect(screen.getByRole('heading', { name: 'Kind rest' })).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Continue' })).toBeTruthy()
  })
  it('offers what goes on at the page of a package, while that page is there', () => {
    const forms = {
      ...kind('forms', 'page'),
      page: '/forms/new',
      next: 'You choose a form.',
    }
    const brings = (enabled: boolean): InstalledExtension => ({
      name: 'forms',
      assets_base_path: '',
      enabled,
      manifest: {
        name: 'forms',
        version: '1',
        ui: {
          routes: [{ path: '/forms', module: '/forms.js', whole_page: true }],
        },
      },
    })
    const picker = (enabled: boolean) => (
      <InstalledExtensions value={[brings(enabled)]}>
        <SourceKindPicker
          kinds={{ state: 'available', data: { items: [forms] } }}
          onUpload={vi.fn()}
        />
      </InstalledExtensions>
    )
    const { rerender } = render(picker(true))
    expect(screen.getByText('You choose a form.')).toBeTruthy()
    rerender(picker(false))
    expect(screen.queryByText('Kind forms')).toBeNull()
  })
  it('says how to add a package when none is installed', () => {
    render(
      <SourceKindPicker
        kinds={{ state: 'available', data: { items: [] } }}
        onUpload={() => {}}
      />,
    )
    expect(screen.getAllByRole('button').map((one) => one.ariaLabel)).toEqual([
      'Copy the command',
    ])
    expect(screen.getByText(/phlo packages search ingestion/)).toBeTruthy()
  })
  it('reports an unreadable list instead of guessing', () => {
    render(
      <SourceKindPicker
        kinds={{ state: 'unavailable', error: 'phlo API is unavailable.' }}
        onUpload={() => {}}
      />,
    )
    expect(screen.getByRole('alert').textContent).toContain(
      'phlo API is unavailable.',
    )
  })
})
