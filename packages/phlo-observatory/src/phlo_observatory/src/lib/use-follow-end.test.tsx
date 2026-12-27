// @vitest-environment jsdom
/** Checks that a growing list stays at its end, and leaves alone whoever scrolled up. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { useFollowEnd } from './use-follow-end'

const shown = 100
let height = 300
/** What the browser tells about, by the element whose size it watches. */
let watched: Map<Element, () => void>

function List() {
  const { list, inside, follow } = useFollowEnd()
  return (
    <>
      <div ref={list} role="log">
        <div ref={inside}>
          <details>
            <summary>More</summary>
          </details>
        </div>
      </div>
      <button onClick={follow}>Send</button>
    </>
  )
}

const log = () => screen.getByRole('log')
/** jsdom lays nothing out, so a test says how long the list is. */
const grow = (to: number) => {
  height = to
  watched.get(log().firstElementChild!)?.()
}
const scroll = (to: number) => {
  log().scrollTop = to
  fireEvent.scroll(log())
}

beforeEach(() => {
  height = 300
  watched = new Map()
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(private onSize: () => void) {}
      observe = (element: Element) => watched.set(element, this.onSize)
      disconnect = vi.fn()
    },
  )
  vi.spyOn(HTMLElement.prototype, 'scrollHeight', 'get').mockImplementation(
    () => height,
  )
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(shown)
  render(<List />)
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('goes along when something is added, whatever it is', () => {
  grow(500)
  expect(log().scrollTop).toBe(500)
})

it('goes on when it grew before the browser told of the last scroll', () => {
  scroll(200)
  height = 500
  fireEvent.scroll(log())
  grow(600)
  expect(log().scrollTop).toBe(600)
})

it('sees someone scroll up before the browser told of the last scroll', () => {
  scroll(200)
  grow(400)
  scroll(260)
  grow(600)
  expect(log().scrollTop).toBe(260)
})

it('leaves whoever scrolled up where they are, until they are back at the end', () => {
  scroll(200)
  scroll(180)
  grow(500)
  expect(log().scrollTop).toBe(180)
  scroll(400)
  grow(600)
  expect(log().scrollTop).toBe(600)
})

it('stays at what someone unfolds, and goes to the end when they ask again', () => {
  scroll(200)
  fireEvent.click(screen.getByText('More'))
  grow(500)
  expect(log().scrollTop).toBe(200)
  fireEvent.click(screen.getByText('Send'))
  expect(log().scrollTop).toBe(500)
})
