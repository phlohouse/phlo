/** The parts of Settings that are about who answers: how it goes, its key, and which models it has. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import {
  getAssistant,
  getModelNames,
  testAssistant,
} from '@/lib/data/api/assistant'
import { ago, span } from '@/lib/time'
import { useAsk } from '@/lib/use-ask'
import { useRead } from '@/lib/use-read'
import { counted, number } from '@/lib/words'
import { ActionButton } from '@/components/phlo/action-button'
import { FactStrip } from '@/components/ui/facts'
import { ListPad } from '@/components/ui/split'
import { Notice } from '@/components/ui/notice'
import type { AssistantState } from '@/lib/data/api/assistant'
import type { Env } from '@/lib/data/types'

/** 1.2 million, 40 thousand, 800. */
function many(value: number) {
  if (value >= 1_000_000)
    return `${number(Math.round(value / 100_000) / 10)} million`
  if (value >= 10_000) return `${number(Math.round(value / 1000))} thousand`
  return number(value)
}

type One = Pick<AssistantState, 'ready' | 'why' | 'last'>

function how({ ready, last }: One, busy: boolean) {
  if (busy) return 'Trying it…'
  if (!ready) return <span className="text-bad-text">Not ready</span>
  if (!last) return 'Not tried yet'
  const when = ago(last.at, new Date().toISOString())
  return last.works ? (
    <span className="text-ok-text">Working, tried {when}</span>
  ) : (
    <span className="text-bad-text">Did not answer, {when}</span>
  )
}

const troubleOf = ({ why, last }: One) =>
  why ?? (last && !last.works ? last.why : null)

/** Who gets to see what people ask. */
function whereTo({ where, stays_here, chat }: AssistantState) {
  if (!where) return 'Nothing goes anywhere until it is ready.'
  const outside = 'outside your lakehouse'
  if (!stays_here && chat?.where === where)
    return `What people ask goes to ${where}, ${outside}.`
  const sql = `Questions for SQL and drafts go to ${where}, ${stays_here ? 'and nowhere else' : outside}.`
  if (!chat)
    return `${sql} There is no chat: that needs a company’s model, which you can choose below.`
  return chat.where ? `${sql} The chat goes to ${chat.where}, ${outside}.` : sql
}

type Which = 'writer' | 'chat'

/** Tries the models, and by itself one that was just chosen. */
function useTries(env: Env, state: AssistantState | null) {
  const router = useRouter()
  const { run, trouble } = useAsk(env)
  const [now, setNow] = React.useState<Which | null>(null)
  const start = async (which: Array<Which>) => {
    for (const one of which) {
      setNow(one)
      await run(() => testAssistant({ data: { env, chat: one === 'chat' } }))
    }
    setNow(null)
    await router.invalidate()
  }
  const ready: Array<Which> = []
  if (state?.ready) ready.push('writer')
  if (state?.chat?.ready) ready.push('chat')
  const fresh = ready.filter(
    (one) => !(one === 'chat' ? state?.chat : state)?.last,
  )
  const untried = fresh.length
    ? JSON.stringify([fresh, state?.model, state?.chat?.model])
    : null
  const tried = React.useRef<string | null>(null)
  const latest = React.useRef(() => start(fresh))
  latest.current = () => start(fresh)
  React.useEffect(() => {
    if (!untried || tried.current === untried) return
    tried.current = untried
    void latest.current()
  }, [untried])
  return { now, ready, trouble, start: () => void start(ready) }
}

/** What is wrong with either of them. When both lack the same, it says so once. */
function troublesOf(state: AssistantState, trouble: string | null) {
  const { chat } = state
  const found = [
    ['SQL and drafts', troubleOf(state)],
    ['Chat', chat && state.ready ? troubleOf(chat) : null],
  ]
    .filter(([, why]) => why)
    .map(([who, why]) => `${who}: ${why}`)
  return found.length || !trouble ? found : [trouble]
}

function askedBy({ used, answer_seconds }: AssistantState) {
  if (!used.asks) return 'Nobody yet'
  const who = `${counted(used.people, 'person', 'people')}, ${counted(used.asks, 'time')}`
  return answer_seconds === null
    ? who
    : `${who}, answered in ${span(answer_seconds)}`
}

/** How the models do now. */
export function AssistantNow({ env }: { env: Env }) {
  const read = useRead(['assistant-now', env], () =>
    getAssistant({ data: { env } }),
  )
  const state = read.value
  const tries = useTries(env, state)
  if (read.error)
    return (
      <Notice tone="bad" strip data-check="unread">
        {read.error}
      </Notice>
    )
  if (!state?.enabled) return null
  const { used, chat } = state
  return (
    <div className="@container shrink-0">
      <FactStrip
        items={[
          ['SQL and drafts', how(state, tries.now === 'writer')],
          ['Chat', chat ? how(chat, tries.now === 'chat') : 'None'],
          [
            'Used this month',
            used.limit
              ? `${many(used.tokens)} of ${many(used.limit)} tokens`
              : `${many(used.tokens)} tokens`,
          ],
          ['Asked by', askedBy(state)],
        ]}
      />
      {troublesOf(state, tries.trouble).map((trouble) => (
        <Notice key={trouble} tone="bad" strip className="border-t-0">
          {trouble}
        </Notice>
      ))}
      <ListPad className="flex flex-wrap items-center gap-x-3 gap-y-2 text-[13px] text-text-2">
        <span className="min-w-0 flex-1 basis-60">{whereTo(state)}</span>
        <Link
          to="/settings/asked"
          search={{ env }}
          className="text-link underline-offset-4 hover:underline"
        >
          See what people asked
        </Link>
        <ActionButton
          operation="v1_assistant_test"
          variant="outline"
          disabled={tries.now !== null || !tries.ready.length}
          onClick={tries.start}
        >
          Try it now
        </ActionButton>
      </ListPad>
    </div>
  )
}

/** Where the key goes. The key itself never shows on a page. */
export function KeyRow({ env, chat = false }: { env: Env; chat?: boolean }) {
  return (
    <li className="grid min-h-11 grid-cols-[minmax(0,1fr)] items-center gap-x-6 gap-y-1.5 border-b border-line-soft px-3 py-1.5 text-[13px] sm:grid-cols-[minmax(0,1fr)_240px]">
      <span className="min-w-0">
        <span className="block font-medium">Its key</span>
        <span className="block text-[12.5px] leading-snug text-muted-foreground">
          {chat
            ? 'PHLO_ASSISTANT_CHAT_KEY, among the project’s passwords.'
            : 'PHLO_ASSISTANT_KEY, among the project’s passwords. A model that you run often needs none.'}
        </span>
      </span>
      <span className="flex sm:justify-end">
        <Link
          to="/passwords"
          search={{ env }}
          className="text-link underline-offset-4 hover:underline"
        >
          Passwords and keys
        </Link>
      </span>
    </li>
  )
}

export function useModelNames(
  env: Env,
  chat: boolean,
  shows: boolean,
  saved: boolean,
) {
  const read = useRead(
    ['assistant-models', env, chat],
    () => getModelNames({ data: { env, chat } }),
    shows && saved,
  )
  return saved ? (read.value?.items ?? []) : []
}
