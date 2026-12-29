// @vitest-environment jsdom
/** Checks what a pane shows when there is less to show than usual. */
import { cleanup, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, expect, it, vi } from 'vitest'
import { Trend } from '@/components/ui/marks'
import { RunPane } from './run'

vi.mock('@/lib/use-read', () => ({
  useRead: () => ({
    value: null,
    error: 'There is no such run.',
    pending: false,
    failing: false,
  }),
}))

afterEach(cleanup)

it('goes back to the list from a run that is no longer there', async () => {
  const onBack = vi.fn()
  render(<RunPane env="dev" id="gone" onBack={onBack} />)
  expect(screen.getByText(/There is no such run/)).toBeTruthy()
  await userEvent.click(
    screen.getByRole('button', { name: 'Back to the list' }),
  )
  expect(onBack).toHaveBeenCalledOnce()
})

const heights = (points: Array<number>) => {
  const { container } = render(<Trend label="Average" points={points} />)
  const line = container.querySelector('polyline')?.getAttribute('points') ?? ''
  return {
    line: line.split(' ').map((point) => Number(point.split(',')[1])),
    nought: container.querySelector('line')?.getAttribute('y1'),
  }
}

it('draws amounts below nought below its line', () => {
  expect(heights([1, 2])).toEqual({ line: [52, 4], nought: undefined })
  expect(heights([-5, 5, 0])).toEqual({ line: [100, 4, 52], nought: '52' })
  const all = heights([-3, -1])
  expect(all.line[0]).toBe(100)
  expect(all.line[1]).toBeCloseTo(36)
})
