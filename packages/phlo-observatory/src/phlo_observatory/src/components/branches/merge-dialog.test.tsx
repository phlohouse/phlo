// @vitest-environment jsdom
import * as React from 'react'
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it } from 'vitest'
import { axe } from 'vitest-axe'
import { Button } from '@/components/ui/button'
import { MergeDialog } from './merge-dialog'

afterEach(cleanup)

const mainRef = {
  env: 'prod' as const,
  name: 'main',
  type: 'BRANCH' as const,
  hash: '1234567890abcdef',
  protected: true,
}

describe('the dialog that signs a merge', () => {
  it('has named controls and keeps the keyboard inside', async () => {
    const user = userEvent.setup()
    function SignatureHarness() {
      const [open, setOpen] = React.useState(false)
      return (
        <>
          <Button onClick={() => setOpen(true)}>Open signature dialog</Button>
          <MergeDialog
            open={open}
            branch={{ ...mainRef, name: 'prod-feature', protected: false }}
            target={mainRef}
            busy={false}
            onClose={() => setOpen(false)}
            onChecks={() => undefined}
            onTrial={() => undefined}
            onMerge={() => undefined}
            onMessageChange={() => undefined}
          />
        </>
      )
    }

    render(<SignatureHarness />)
    const opener = screen.getByRole('button', { name: 'Open signature dialog' })
    await user.click(opener)

    const dialog = await screen.findByRole('dialog', {
      name: /Merge prod-feature into main/,
    })
    await waitFor(() =>
      expect(dialog.contains(document.activeElement)).toBe(true),
    )
    expect(
      within(dialog).getByRole('textbox', {
        name: 'What changes, and why?',
      }),
    ).toBeTruthy()
    expect(
      within(dialog).getByRole('button', { name: 'Sign and merge' }),
    ).toBeTruthy()
    await user.tab()
    expect(dialog.contains(document.activeElement)).toBe(true)
    const results = await axe(document.body)
    expect(results.violations).toHaveLength(0)
    await user.keyboard('{Escape}')
    await waitFor(() =>
      expect(document.querySelector('[role="dialog"]')).toBeNull(),
    )
    expect(document.activeElement).toBe(opener)
  })
})
