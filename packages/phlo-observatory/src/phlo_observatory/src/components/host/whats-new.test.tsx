// @vitest-environment jsdom
/** Checks that the release notes read well, and that what is missing from them is said. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { WhatsNewBlock } from './whats-new'
import type { WhatsNew } from '@/lib/data/api/upgrades'

const notes: WhatsNew = {
  problem: null,
  from_at: null,
  to_at: null,
  link: 'https://github.com/phlohouse/phlo/compare/a...b',
  sections: [
    {
      name: 'Added',
      count: 1,
      notes: [{ about: ['phlo-api'], text: 'Read `phlo why` **here**' }],
    },
    { name: 'Fixed', count: 50, notes: [{ about: [], text: 'A lock' }] },
  ],
  left_out: 3,
}
afterEach(cleanup)

it('opens the short sections and says what is not shown', async () => {
  const { container } = render(<WhatsNewBlock notes={notes} />)
  const [added, fixed] = container.querySelectorAll('details')
  expect([added?.open, fixed?.open]).toEqual([true, false])
  expect(added?.textContent).toBe('New (1)phlo-api: Read phlo why here')
  expect(added?.querySelector('code')?.textContent).toBe('phlo why')
  expect(fixed?.textContent).toContain('And 49 others.')
  screen.getByText(/3 notes left out/)
  screen.getByRole('link', { name: 'Every change on GitHub' })
  expect((await axe(container)).violations).toEqual([])
})

it('says why there are no notes', () => {
  const none = { ...notes, sections: [], left_out: 0 }
  render(<WhatsNewBlock notes={{ ...none, problem: 'Git is not here.' }} />)
  screen.getByText('Git is not here.')
  cleanup()
  render(<WhatsNewBlock notes={none} />)
  screen.getByText(/nothing new about this project/)
})
