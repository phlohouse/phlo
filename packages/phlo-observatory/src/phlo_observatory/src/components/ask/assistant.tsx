/** Whether the project has a language model to ask, and the chat that every page can open. */
import * as React from 'react'
import { useRouterState } from '@tanstack/react-router'
import { getAssistant } from '@/lib/data/api/assistant'
import { useMainRouter } from '@/lib/panes/context'
import { useNarrow } from '@/lib/use-narrow'
import { useRead } from '@/lib/use-read'
import { useActionPermission } from '@/components/phlo/action-availability'
import type { AskAbout, AssistantState } from '@/lib/data/api/assistant'
import type { Env } from '@/lib/data/types'

type Shown = {
  env: Env
  state: AssistantState | null
  /** Why nobody knows whether there is a model. */
  error: string | null
  /** You may ask, where there is a model. */
  allowed: boolean
  /** It can write SQL and drafts for you now. */
  ready: boolean
  /** It is on, and you may ask. The way to the chat shows also when nobody answers there yet. */
  shows: boolean
  open: boolean
  setOpen: (open: boolean) => void
  /** The chat is the whole page now, instead of beside one. */
  full: boolean
  /** Gives the chat the whole page. It goes on being about what it was about. */
  fill: (about: AskAbout | null) => void
  /** Goes back to the page before, with the chat beside it or without it. */
  leave: (beside: boolean) => void
  /** What the chat takes along, when a button chose that rather than the page. */
  chosen: AskAbout | null
  openChat: (about: AskAbout) => void
  /** The SQL that is open on the page. The chat reads it when something is asked. */
  sql: React.RefObject<string>
}

const AssistantContext = React.createContext<Shown | null>(null)

export function AssistantProvider({
  env,
  away,
  children,
}: {
  env: Env
  /** Nothing answers, and every page says so instead of what it shows. */
  away: boolean
  children: React.ReactNode
}) {
  const allowed = useActionPermission('v1_assistant_ask').allowed
  const read = useRead(
    ['assistant', env],
    () => getAssistant({ data: { env } }),
    allowed,
  )
  const [open, setOpen] = React.useState(false)
  const [chosen, setChosen] = React.useState<AskAbout | null>(null)
  const sql = React.useRef('')
  // A button's choice holds for the page it was on.
  const page = useRouterState({ select: (state) => state.location.pathname })
  // Its own page is never beside another, so it goes by the browser's address.
  const router = useMainRouter()
  const href = useRouterState({
    router,
    select: (state): string => state.location.href,
  })
  const onItsPage = useRouterState({
    router,
    select: (state) => state.location.pathname === '/ask',
  })
  React.useEffect(() => {
    // Its own page has nothing to be about, so there it keeps what it came with.
    if (!onItsPage) setChosen(null)
  }, [page, onItsPage])
  const navigate = router.navigate
  const before = React.useRef<string | null>(null)
  React.useEffect(() => {
    if (!onItsPage) before.current = href
  }, [href, onItsPage])
  const state = read.value
  const on = allowed && state?.enabled === true
  const full = on && onItsPage && !away
  const narrow = useNarrow()
  React.useEffect(() => {
    // Whoever goes on to another page finds the chat beside it. A small screen has no room.
    if (full) setOpen(!narrow)
  }, [full, narrow])
  const value = React.useMemo(
    () => ({
      env,
      state,
      error: read.error,
      allowed,
      shows: on,
      ready: on && state.ready,
      open: open && on,
      setOpen,
      full,
      fill: (about: AskAbout | null) => {
        setChosen(about)
        void navigate({ to: '/ask', search: { env } })
      },
      leave: (beside: boolean) => {
        setOpen(beside)
        if (before.current) router.history.push(before.current)
        else void navigate({ to: '/', search: { env } })
      },
      chosen,
      openChat: (about: AskAbout) => {
        setChosen(about)
        setOpen(true)
      },
      sql,
    }),
    [env, state, read.error, allowed, on, open, full, chosen, navigate, router],
  )
  return <AssistantContext value={value}>{children}</AssistantContext>
}

const without: Shown = {
  env: '',
  state: null,
  error: null,
  allowed: false,
  ready: false,
  shows: false,
  open: false,
  setOpen: () => undefined,
  full: false,
  fill: () => undefined,
  leave: () => undefined,
  chosen: null,
  openChat: () => undefined,
  sql: { current: '' },
}

export const useAssistant = () => React.useContext(AssistantContext) ?? without

/** Lets the chat know the SQL that someone has open. */
export function useOpenSql(sql: string) {
  const { sql: shared } = useAssistant()
  React.useEffect(() => {
    shared.current = sql
    return () => {
      shared.current = ''
    }
  }, [shared, sql])
}

/** Who wrote it, for the foot of SQL and drafts. */
export function answersFrom(state: AssistantState | null) {
  if (!state) return null
  return state.stays_here
    ? `${state.model}, on your own server`
    : `${state.model} at ${state.where ?? 'its provider'}`
}
