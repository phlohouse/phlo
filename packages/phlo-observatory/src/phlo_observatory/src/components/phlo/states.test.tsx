// @vitest-environment jsdom
/** Checks what a page says while it loads. */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { PageSkeleton } from './states'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it('says that it is slow only once it is', () => {
  vi.useFakeTimers()
  render(<PageSkeleton />)
  expect(screen.queryByText(/slower than usual/)).toBeNull()
  act(() => vi.advanceTimersByTime(5_000))
  expect(screen.getByText(/slower than usual/)).toBeTruthy()
})
