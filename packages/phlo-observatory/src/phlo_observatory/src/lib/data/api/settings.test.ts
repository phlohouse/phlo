/** Verifies that a refused save says what to do, whatever words the API used. */
import { expect, it, vi } from 'vitest'
import { PhloApiError, phloApi } from './client'
import { getSettings } from './settings'

vi.mock('@tanstack/react-start', async (original) => {
  const builder = { validator: () => builder, handler: (run: unknown) => run }
  return { ...(await original<object>()), createServerFn: () => builder }
})
vi.mock('./client', async (original) => ({
  ...(await original<object>()),
  phloApi: vi.fn(),
}))

it('says that someone else saved first, by the number of the error', async () => {
  vi.mocked(phloApi).mockRejectedValue(new PhloApiError(409, 'Refused.'))
  await expect(getSettings()).rejects.toThrow(
    /Someone else changed the settings/,
  )
})
