/** Whether the project has a language model to ask, and the chat that every page can open. */
import * as React from 'react'
import { useRouterState } from '@tanstack/react-router'
import { getAssistant } from '@/lib/data/api/assistant'
import { useRead } from '@/lib/use-read'
import { useActionPermission } from '@/components/phlo/action-availability'
import type { AskAbout, AssistantState } from '@/lib/data/api/assistant'
import type { Env } from '@/lib/data/types'

type Shown = {
  env: Env
  state: AssistantState | null
  /** It can write SQL and drafts for you now. */
  ready: boolean
  /** The project has a chat, and you may ask, so the way to it shows also when it can't answer. */
  shows: boolean
  open: boolean
  setOpen: (open: boolean) => void
  /** What the chat takes along, when a button chose that rather than the page. */
  chosen: AskAbout | null
  openChat: (about: AskAbout) => void
  /** The SQL that is open on the page. The chat reads it when something is asked. */
  sql: React.RefObject<string>
}

const AssistantContext = React.createContext<Shown | null>(null)

export function AssistantProvider({
  env,
  children,
}: {
  env: Env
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
  React.useEffect(() => setChosen(null), [page])
  const state = read.value
  const on = allowed && state?.enabled === true
  const shows = on && state.chat !== null
  const value = React.useMemo(
    () => ({
      env,
      state,
      shows,
      ready: on && state.ready,
      open: open && shows,
      setOpen,
      chosen,
      openChat: (about: AskAbout) => {
        setChosen(about)
        setOpen(true)
      },
      sql,
    }),
    [env, state, on, shows, open, chosen],
  )
  return <AssistantContext value={value}>{children}</AssistantContext>
}

const without: Shown = {
  env: '',
  state: null,
  ready: false,
  shows: false,
  open: false,
  setOpen: () => undefined,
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
