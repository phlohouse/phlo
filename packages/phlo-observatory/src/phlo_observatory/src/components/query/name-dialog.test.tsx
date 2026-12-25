// @vitest-environment jsdom
/** Checks who gets a query that someone saves. */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import { NameDialog } from './name-dialog'
import type { ComponentProps } from 'react'

afterEach(cleanup)

type Opened = Partial<
  Pick<ComponentProps<typeof NameDialog>, 'why' | 'taken'> & {
    personal: boolean
    canShare: boolean
  }
>

function open({
  why = 'name',
  personal = true,
  canShare = true,
  taken = () => false,
}: Opened = {}) {
  const onSave = vi.fn()
  render(
    <NameDialog
      open
      why={why}
      name="Orders"
      now="workspace"
      saving={{ personal, canShare }}
      taken={taken}
      onClose={() => undefined}
      onSave={onSave}
    />,
  )
  return onSave
}
const press = (name: string) =>
  fireEvent.click(screen.getByRole('button', { name }))

it('saves for one person unless they pick everyone', () => {
  const alone = open()
  press('Save')
  expect(alone).toHaveBeenCalledWith('Orders', 'user')
  cleanup()
  const shared = open()
  press('Everyone in the workspace')
  press('Save')
  expect(shared).toHaveBeenCalledWith('Orders', 'workspace')
})

it('offers no choice to who may not share', () => {
  const onSave = open({ canShare: false })
  expect(screen.queryByText('Everyone in the workspace')).toBeNull()
  press('Save')
  expect(onSave).toHaveBeenCalledWith('Orders', 'user')
})

it('says nothing about people in a lakehouse without sign-in', () => {
  const onSave = open({ personal: false })
  expect(screen.queryByText('Who can see it')).toBeNull()
  press('Save')
  expect(onSave).toHaveBeenCalledWith('Orders', 'workspace')
})

it('looks for the name only in the list that the query goes to', () => {
  const onSave = open({
    taken: (_name, scope) => scope === 'user',
  })
  press('Save')
  expect(onSave).not.toHaveBeenCalled()
  press('Everyone in the workspace')
  press('Save')
  expect(onSave).toHaveBeenCalledWith('Orders', 'workspace')
})

it('leaves a renamed query with the people who have it', () => {
  const onSave = open({ why: 'rename' })
  press('Rename it')
  expect(onSave).toHaveBeenCalledWith('Orders', 'workspace')
})
