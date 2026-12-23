/** Keeps what was picked in a list in the address, so that a link and the back button find it. */
import { useNavigate } from '@tanstack/react-router'

export function usePick(pick: string | undefined) {
  const navigate = useNavigate()
  const to = (next: string | undefined, replace: boolean) =>
    void navigate({
      to: '.',
      search: (previous) => ({ ...previous, pick: next }),
      replace,
      resetScroll: false,
    })
  return {
    // Going through a list is one step back, not one for each line.
    open: (id: string) => to(id, pick !== undefined),
    back: () => to(undefined, false),
  }
}
