// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'
import { useWording } from './use-wording'

afterEach(cleanup)

const start = () => {
  const { result } = renderHook(() => useWording())
  return {
    now: () => result.current,
    does: (step: (wording: ReturnType<typeof useWording>) => void) =>
      act(() => step(result.current)),
  }
}
const drafts = {
  city: { text: 'Where it was sold', unsure: '' },
  day: { text: 'The day', unsure: 'Of the order or the payment?' },
}

describe('going over descriptions', () => {
  it('saves only what someone accepted', () => {
    const { now, does } = start()
    does((words) => words.offer(drafts))
    expect(now().accepted).toEqual({})
    does((words) => words.accept('city'))
    expect(now().accepted).toEqual({ city: 'Where it was sold' })
    expect([now().count, now().left]).toEqual([2, 1])
  })

  it('does not bring back a draft that was discarded', () => {
    const { now, does } = start()
    does((words) => words.offer({ city: drafts.city }))
    does((words) => words.discard('city'))
    // The answer comes in parts, each with all that came before.
    does((words) => words.offer(drafts))
    expect(now().of('city')).toBeUndefined()
    expect(now().of('day')?.state).toBe('draft')
  })

  it('keeps what someone is writing when a draft for it comes', () => {
    const { now, does } = start()
    does((words) => words.edit('city', 'City'))
    does((words) => words.write('city', 'City of the shop'))
    does((words) => words.offer(drafts))
    expect(now().of('city')?.text).toBe('City of the shop')
  })

  it('goes back to the draft, also after a change to it', () => {
    const { now, does } = start()
    does((words) => words.offer(drafts))
    does((words) => words.edit('day', 'ignored'))
    does((words) => words.write('day', 'Day of the order'))
    does((words) => words.accept('day'))
    expect(now().accepted).toEqual({ day: 'Day of the order' })
    does((words) => words.goBack('day'))
    expect(now().of('day')).toMatchObject({ ...drafts.day, state: 'draft' })
  })

  it('leaves nothing when an edit by hand is cancelled', () => {
    const { now, does } = start()
    does((words) => words.edit('city', 'City'))
    does((words) => words.goBack('city'))
    expect(now().count).toBe(0)
  })
})
