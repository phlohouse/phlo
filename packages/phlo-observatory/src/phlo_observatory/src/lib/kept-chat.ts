/**
 * Keeps whether Flo is open beside the pages, and which chat it has, in this browser tab. The
 * page can then be loaded again without losing either. The words stay on the server.
 */
import { z } from 'zod'

const keptSchema = z.object({
  open: z.boolean().catch(false),
  chat: z.string().max(128).optional().catch(undefined),
})
type Kept = z.infer<typeof keptSchema>

const keyFor = (owner: string) => `phlo-chat:${owner}`

/** What this tab had, for whoever is signed in and the environment they look at. */
export function keptChat(owner: string): Kept {
  try {
    return keptSchema.parse(
      JSON.parse(window.sessionStorage.getItem(keyFor(owner)) ?? '{}'),
    )
  } catch {
    return { open: false }
  }
}

export function keepChat(owner: string, change: Partial<Kept>) {
  try {
    window.sessionStorage.setItem(
      keyFor(owner),
      JSON.stringify({ ...keptChat(owner), ...change }),
    )
  } catch {
    // Full or switched off: it then lasts until the page is loaded again.
  }
}
