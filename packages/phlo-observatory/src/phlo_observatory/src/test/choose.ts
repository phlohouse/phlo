/** Picks an option of the shared Select, as someone with a mouse does. */
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'

export async function choose(name: string, option: string) {
  const user = userEvent.setup()
  await user.click(screen.getByRole('combobox', { name }))
  await user.click(await screen.findByRole('option', { name: option }))
}
