/** Checks how the things that happen to an incident are told. */
import { expect, it } from 'vitest'
import { deliveryWords, eventWords } from './events'

it('does not say that something was paused when nothing was', () => {
  expect(deliveryWords('pause', 'delivered', [])).toMatch(/nothing to pause/)
  expect(
    eventWords('effect_delivery', {
      effect: 'pause',
      status: 'delivered',
      schedules: ['schedule_0_6_*_*_*'],
    }),
  ).toMatchObject({ title: 'Paused: “Every day at 06:00”', told: true })
})

it('says which schedules run again', () => {
  expect(deliveryWords('resume', 'delivered', ['schedule_0_6_*_*_*'])).toBe(
    'Started again: “Every day at 06:00”',
  )
  expect(deliveryWords('resume', 'delivered', [])).toMatch(/another incident/)
})

it('says why nobody could be told', () => {
  expect(
    eventWords('effect_delivery', {
      effect: 'notification',
      status: 'failed',
      error: 'Your account may not send alerts.',
    }),
  ).toEqual({
    title: 'Nobody could be told',
    more: 'Your account may not send alerts.',
    told: true,
  })
})
