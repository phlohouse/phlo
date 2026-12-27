// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { axe } from 'vitest-axe'
import { ResizeLine } from '@/components/ui/resize'
import { sizesInitScript } from '@/lib/sizes'

const kept = () => JSON.parse(localStorage.getItem('phlo-sizes') ?? '{}')
const shown = (name: string) =>
  document.documentElement.style.getPropertyValue(`--size-${name}`)

// jsdom lays nothing out, so each part is as wide as the page would make it: 100 to 500.
beforeEach(() => {
  HTMLElement.prototype.setPointerCapture = vi.fn()
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(
    function (this: HTMLElement) {
      const name = this.dataset.part
      const size = name
        ? Math.min(500, Math.max(100, parseInt(shown(name) || '240', 10)))
        : 1000
      return { width: size, height: size } as DOMRect
    },
  )
})

afterEach(() => {
  cleanup()
  localStorage.clear()
  document.documentElement.removeAttribute('style')
  vi.restoreAllMocks()
})

function show(sizes: 'before' | 'after') {
  const { container } = render(
    <div>
      <div data-part="tables" />
      <ResizeLine
        name="tables"
        label="Width of the list"
        sizes={sizes}
        className="block"
      />
      <div data-part="tables" />
    </div>,
  )
  return {
    container,
    line: screen.getByRole('separator', { name: 'Width of the list' }),
  }
}

function drag(line: HTMLElement, by: number) {
  fireEvent.pointerDown(line, { button: 0, clientX: 300 })
  fireEvent.pointerMove(line, { clientX: 300 + by })
  fireEvent.pointerUp(line)
}

it.each([
  ['before', 280],
  ['after', 200],
] as const)('sizes the part %s the line and keeps it', (sizes, becomes) => {
  const { line } = show(sizes)
  drag(line, 40)
  expect(shown('tables')).toBe(`${becomes}px`)
  expect(kept()).toEqual({ tables: becomes })
  expect(line.getAttribute('aria-valuenow')).toBe(String(becomes))
})

it('keeps what the part became, not how far someone dragged', () => {
  const { line } = show('before')
  drag(line, 2000)
  expect(kept()).toEqual({ tables: 500 })
})

it('keeps the browser from dragging what lies below, and can go on with the keyboard', () => {
  const { line } = show('before')
  expect(fireEvent.mouseDown(line)).toBe(false)
  expect(document.activeElement).toBe(line)
})

it('takes a click for no drag', () => {
  const { line } = show('before')
  drag(line, 1)
  expect(kept()).toEqual({})
})

it('moves with the keyboard, and goes back to its usual size', () => {
  const { line } = show('before')
  fireEvent.keyDown(line, { key: 'ArrowRight' })
  expect(kept()).toEqual({ tables: 256 })
  fireEvent.keyDown(line, { key: 'ArrowLeft', shiftKey: true })
  expect(kept()).toEqual({ tables: 192 })
  fireEvent.keyDown(line, { key: 'Home' })
  expect(kept()).toEqual({ tables: 100 })
  fireEvent.keyDown(line, { key: 'End' })
  expect(kept()).toEqual({ tables: 500 })
  fireEvent.keyDown(line, { key: 'Enter' })
  expect(kept()).toEqual({})
  expect(shown('tables')).toBe('')
})

it('goes back to its usual size with a double click', () => {
  const { line } = show('before')
  drag(line, 40)
  fireEvent.dblClick(line)
  expect(kept()).toEqual({})
})

it('says how small and how large the part can be', () => {
  const { line } = show('before')
  fireEvent.focus(line)
  expect(
    ['min', 'now', 'max'].map((at) => line.getAttribute(`aria-value${at}`)),
  ).toEqual(['100', '240', '500'])
  expect(shown('tables')).toBe('')
})

it('can be used without seeing it', async () => {
  const { container } = show('before')
  expect((await axe(container)).violations).toEqual([])
})

it('sets kept sizes before the page shows, and passes over what is not one', () => {
  localStorage.setItem(
    'phlo-sizes',
    JSON.stringify({ menu: 300, chat: 'wide', 'a;b': 1 }),
  )
  window.eval(sizesInitScript)
  expect(document.documentElement.getAttribute('style')).toBe(
    '--size-menu: 300px;',
  )
})
