// @vitest-environment jsdom
/** The drawing names the branch it really compares with, and says the same in words. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import { BranchGraph } from './branch-graph'

afterEach(cleanup)

const graph = { base: 'base123', commits: ['work456'], behind: 2 }

it('draws a branch beside the branch it goes into', () => {
  render(
    <BranchGraph
      name="sandbox"
      targetName="release_test"
      graph={graph}
      commits={[{ hash: 'work456', message: 'Load orders' }]}
    />,
  )
  const drawing = screen.getByRole('group')
  expect(drawing.getAttribute('aria-label')).toBe(
    'Branch sandbox forks from release_test at commit base123 and adds 1 commit; release_test has 2 new commits since.',
  )
  expect(drawing.textContent).toContain('+2 on release_test')
  expect(drawing.textContent).not.toContain('main')
  expect(
    screen.getByText('release_test: fork point base123, then 2 newer commits'),
  ).toBeTruthy()
  expect(screen.getByText('sandbox: work456 · Load orders')).toBeTruthy()
})

it('draws a branch that has nothing of its own yet', () => {
  render(
    <BranchGraph
      name="sandbox"
      targetName="main"
      graph={{ ...graph, commits: [], behind: 0 }}
    />,
  )
  expect(screen.getByRole('group').getAttribute('aria-label')).toContain(
    'adds 0 commits; main has no new commits since.',
  )
})
