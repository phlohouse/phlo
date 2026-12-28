/** Notifications of the browser itself, for someone who has Observatory open but looks elsewhere. */
import * as React from 'react'
import { remember, useRemembered } from '@/lib/remembered'

const chosen = 'phlo:desktop-notices'

export type DesktopNotices = {
  /** `no-way` where this browser cannot, or not at this address. */
  state: 'on' | 'off' | 'refused' | 'no-way'
  /** Asks for permission, so it has to come from a click. */
  turn: (on: boolean) => Promise<void>
}

const permission = () =>
  typeof window !== 'undefined' &&
  'Notification' in window &&
  window.isSecureContext
    ? Notification.permission
    : null

/** Whether this browser shows notifications of its own. Each browser has its own answer. */
export function useDesktopNotices(): DesktopNotices {
  const wanted = useRemembered(chosen, (kept) => kept === true)
  const [allowed, setAllowed] = React.useState<NotificationPermission | null>(
    null,
  )
  // Nobody can ask for it while the page is made on the server.
  React.useEffect(() => setAllowed(permission()), [wanted])
  const turn = async (on: boolean) => {
    if (on && permission() === 'default') await Notification.requestPermission()
    setAllowed(permission())
    remember(chosen, on && permission() === 'granted')
  }
  const state =
    allowed === null
      ? 'no-way'
      : allowed === 'denied'
        ? 'refused'
        : wanted && allowed === 'granted'
          ? 'on'
          : 'off'
  return { state, turn }
}

/** Shows one. A second tab that shows the same one takes its place, so it is there once. */
export function showDesktopNotice(
  { id, title, body }: { id: string; title: string; body: string },
  onOpen: () => void,
) {
  try {
    const notice = new Notification(title, { body, tag: id })
    notice.onclick = () => {
      window.focus()
      onOpen()
      notice.close()
    }
  } catch {
    // A phone's browser has the word but not the way. The bell still says it.
  }
}
