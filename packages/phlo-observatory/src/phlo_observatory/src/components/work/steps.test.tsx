// @vitest-environment jsdom
/** Each step says its state without its color, and how long it took. */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { StepList } from './steps'
import type { Step } from './steps'

const step = (
  name: string,
  state: Step['state'],
  seconds: number | null = null,
  more: Partial<Step> = {},
): Step => ({ name, state, seconds, about: null, ...more })
const lines = () =>
  screen
    .getAllByRole('listitem')
    .map((line) =>
      [
        line.querySelector('[role=img]')?.getAttribute('aria-label'),
        line.textContent,
      ]
        .filter(Boolean)
        .join(': '),
    )

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

it('says what is done, what goes on and what is still to come', () => {
  render(
    <StepList
      steps={[
        step('Back up', 'worked', 27),
        step('Stop', 'running', 3, { about: 'trino' }),
        step('Start', 'coming', null, { usual_seconds: 19 }),
      ]}
    />,
  )
  expect(lines()).toEqual([
    'Done: Back up27 s',
    'Going on now: Stoptrino3.0 s',
    'Still to come: StartAbout 19 s',
  ])
})

it('goes on counting while nothing can be read', () => {
  vi.useFakeTimers()
  render(<StepList steps={[step('Stop', 'running', 3)]} />)
  act(() => void vi.advanceTimersByTime(9_000))
  expect(screen.getByText('12 s')).toBeTruthy()
})

it('says that phlo put things back once a step had failed', () => {
  const { rerender } = render(
    <StepList
      steps={[step('Start', 'failed', 4), step('Put it back', 'worked', 2)]}
    />,
  )
  expect(lines()[1]).toBe('Then phlo went back by itself')
  rerender(
    <StepList
      steps={[step('Copy', 'failed', 4), step('Start', 'not_reached')]}
    />,
  )
  expect(lines()).toEqual([
    'Did not work: Copy4.0 s',
    'Not reached: StartNot reached',
  ])
})
