/** Why a run failed, in more words than its error has, with the change that would put it right. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { SparklesIcon } from 'lucide-react'
import { explainedSchema } from '@/lib/data/api/assistant'
import { startChange } from '@/lib/data/api/changes'
import { useAsk } from '@/lib/use-ask'
import { counted, errorWords, listed, tableName } from '@/lib/words'
import { answersFrom, useAssistant } from '@/components/ask/assistant'
import { Markdown } from '@/components/notebooks/markdown'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { Notice, Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import type { Asking } from '@/lib/use-ask'
import type { z } from 'zod'

export function useExplain(run: string) {
  const { env, ready } = useAssistant()
  const asking = useAsk(env)
  return {
    ready,
    asking,
    start: () => void asking.ask({ kind: 'explain', run_id: run }),
  }
}
type Explaining = ReturnType<typeof useExplain>

/** Below what phlo knows by itself. It goes once there is an answer. */
export function ExplainButton({ ready, asking, start }: Explaining) {
  if (!ready || asking.busy || asking.asked?.state === 'done') return null
  return (
    <Button variant="outline" className="mt-2" onClick={start}>
      <SparklesIcon /> Explain further
    </Button>
  )
}

export function Explained({
  run,
  explaining: { asking },
}: {
  run: string
  explaining: Explaining
}) {
  const { state, shows, openChat } = useAssistant()
  const { asked, busy, trouble } = asking
  const found = explainedSchema.safeParse(asked?.result)
  if (!busy && !trouble && !found.success) return null
  return (
    <Block
      title={
        <span className="flex items-center gap-1.5">
          <SparklesIcon className="size-3.5 text-link" aria-hidden /> Explained
          further
        </span>
      }
      aside={found.success ? `by ${answersFrom(state)}` : undefined}
    >
      {busy ? (
        <div className="flex items-center gap-3">
          <Said as="span">{asking.doing}…</Said>
          <Button variant="link" onClick={asking.stop}>
            Stop
          </Button>
        </div>
      ) : found.success ? (
        <div className="flex flex-col gap-2 leading-normal">
          <div className="flex max-w-[90ch] flex-col gap-2">
            {[found.data.cause, found.data.fix].filter(Boolean).map((text) => (
              <Markdown
                key={text}
                source={text}
                className="text-[13px] leading-normal text-foreground"
              />
            ))}
          </div>
          <Fixes run={run} fixes={found.data.fixes}>
            {shows ? (
              <Button variant="outline" onClick={() => openChat({ run })}>
                Ask more about this
              </Button>
            ) : null}
          </Fixes>
          <Shown asked={asked} />
        </div>
      ) : (
        <Notice tone="bad">{trouble}</Notice>
      )}
    </Block>
  )
}

function Fixes({
  run,
  fixes,
  children,
}: {
  run: string
  fixes: z.infer<typeof explainedSchema>['fixes']
  children: React.ReactNode
}) {
  const { env } = useAssistant()
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const [first, ...others] = fixes
  const change = async () => {
    setBusy(true)
    setError(null)
    try {
      const { id } = await startChange({
        data: {
          env,
          model: first.model,
          sql: first.sql,
          also: others.map(({ model, sql }) => ({ model, sql })),
          note: `Put right why run ${run.slice(0, 8)} failed`,
        },
      })
      await navigate({
        to: '/changes/$changeId',
        params: { changeId: id },
        search: { env },
      })
    } catch (reason) {
      setError(errorWords(reason))
      setBusy(false)
    }
  }
  return (
    <>
      <div className="flex flex-wrap items-center gap-2 pt-0.5">
        {fixes.length ? (
          <ActionButton
            operation="v1_change_create"
            disabled={busy}
            title={listed(fixes.map(({ path }) => path))}
            onClick={() => void change()}
          >
            {others.length
              ? `Fix ${counted(fixes.length, 'model')} in a change`
              : `Fix ${tableName(first.model)} in a change`}
          </ActionButton>
        ) : null}
        {children}
      </div>
      <Said tone="bad">{error}</Said>
    </>
  )
}

function Shown({ asked }: { asked: Asking['asked'] }) {
  if (!asked?.shown.length) return null
  const rows = asked.shown.includes('a few rows')
  return (
    <Fold title="What it was shown" className="text-muted-foreground">
      {asked.shown.join(', ').replace(/^./, (first) => first.toUpperCase())}.
      {rows ? '' : ' No rows.'}
    </Fold>
  )
}
