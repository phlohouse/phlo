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

function how(state: AssistantState, busy: boolean) {
  if (busy) return 'Trying it…'
  if (!state.ready)
    return state.enabled ? (
      <span className="text-bad-text">Not ready</span>
    ) : (
      'Off'
    )
  const { last } = state
  if (!last) return 'Not tried yet'
  const when = ago(last.at, new Date().toISOString())
  return last.works ? (
    <span className="text-ok-text">Working, tried {when}</span>
  ) : (
    <span className="text-bad-text">Did not answer, {when}</span>
  )
}

const lastTrouble = ({ last }: AssistantState) =>
  last && !last.works ? last.why : null

function whereTo({ where, stays_here }: AssistantState) {
  if (!where) return 'Nothing goes anywhere until it is ready.'
  return `What people ask goes to ${where}, ${stays_here ? 'and nowhere else' : 'outside your lakehouse'}.`
}

/** How the model does now. It is tried by itself when another one was chosen. */
export function AssistantNow({ env }: { env: Env }) {
  const router = useRouter()
  const read = useRead(['assistant-now', env], () =>
    getAssistant({ data: { env } }),
  )
  const asking = useAsk(env)
  const { run } = asking
  const state = read.value
  const attempt = async () => {
    await run(() => testAssistant({ data: { env } }))
    await router.invalidate()
  }
  const untried = state?.ready && !state.last ? state.model : null
  const tried = React.useRef<string | null>(null)
  const latest = React.useRef(attempt)
  latest.current = attempt
  React.useEffect(() => {
    if (!untried || tried.current === untried) return
    tried.current = untried
    void latest.current()
  }, [untried])
  if (read.error)
    return (
      <Notice tone="bad" strip data-check="unread">
        {read.error}
      </Notice>
    )
  if (!state?.enabled) return null
  const { used } = state
  const why = asking.trouble ?? state.why ?? lastTrouble(state)
  return (
    <div className="@container shrink-0">
      <FactStrip
        items={[
          ['Now', how(state, asking.busy)],
          [
            'Answers in',
            state.answer_seconds === null
              ? 'Not known yet'
              : span(state.answer_seconds),
          ],
          [
            'Used this month',
            used.limit
              ? `${many(used.tokens)} of ${many(used.limit)} tokens`
              : `${many(used.tokens)} tokens`,
          ],
          [
            'Asked by',
            used.asks
              ? `${counted(used.people, 'person', 'people')}, ${counted(used.asks, 'time')}`
              : 'Nobody yet',
          ],
        ]}
      />
      {why ? (
        <Notice tone="bad" strip className="border-t-0">
          {why}
        </Notice>
      ) : null}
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
          disabled={asking.busy || state.why !== null}
          onClick={() => void attempt()}
        >
          Try it now
        </ActionButton>
      </ListPad>
    </div>
  )
}

/** Where the key goes. The key itself never shows on a page. */
export function KeyRow({ env }: { env: Env }) {
  return (
    <li className="grid min-h-11 grid-cols-[minmax(0,1fr)] items-center gap-x-6 gap-y-1.5 border-b border-line-soft px-3 py-1.5 text-[13px] sm:grid-cols-[minmax(0,1fr)_240px]">
      <span className="min-w-0">
        <span className="block font-medium">Its key</span>
        <span className="block text-[12.5px] leading-snug text-muted-foreground">
          PHLO_ASSISTANT_KEY, among the project’s passwords. A model that you
          run often needs none.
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

export function useModelNames(env: Env, shows: boolean, saved: boolean) {
  const read = useRead(
    ['assistant-models', env],
    () => getModelNames({ data: { env } }),
    shows && saved,
  )
  return saved ? (read.value?.items ?? []) : []
}
