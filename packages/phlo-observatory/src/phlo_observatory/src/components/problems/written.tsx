/** The words that Ask phlo writes for someone, who reads them before anything happens. */
import * as React from 'react'
import { SparklesIcon } from 'lucide-react'
import { factsSchema, getProblemsOf } from '@/lib/data/api/problems'
import { moment, useTimeZone } from '@/lib/time'
import { useAsk } from '@/lib/use-ask'
import { useRead } from '@/lib/use-read'
import { ownerName } from '@/lib/words'
import { useAssistant } from '@/components/ask/assistant'
import { FromAsk, SeenAt, Working } from '@/components/problems/found'
import { nameInside } from '@/components/problems/people'
import { problemKey } from '@/components/problems/use-problem'
import { Dot } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { FieldDescription } from '@/components/ui/field'
import { Said } from '@/components/ui/notice'
import { Line, Lines } from '@/components/ui/split'
import type { NewAsk } from '@/lib/data/api/assistant'
import type { Evidence } from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'
import type { z } from 'zod'

/** Has it write something as soon as the form opens. Without a model, nothing happens. */
export function useWritten<T>(env: Env, schema: z.ZodType<T>, ask: NewAsk) {
  const { ready } = useAssistant()
  const asking = useAsk(env)
  const begun = React.useRef(false)
  React.useEffect(() => {
    if (!ready || begun.current) return
    begun.current = true
    void asking.ask(ask)
  }, [ready, asking, ask])
  const { asked } = asking
  const words = asked?.state === 'done' ? schema.safeParse(asked.result) : null
  return { asking, words: words?.success ? words.data : null }
}

export function WrittenBy({
  written: { asking, words },
  says,
}: {
  written: ReturnType<typeof useWritten>
  says: string
}) {
  if (asking.busy) return <Working asking={asking} />
  if (asking.trouble)
    return <Said>Ask phlo didn’t write this one. {asking.trouble}</Said>
  return words ? <FieldDescription>{says}</FieldDescription> : null
}

/** Facts that it looks up for whoever gets a report. Each can be left out. */
export function AddsToReport({
  env,
  table,
  owner,
  words,
  facts,
  onFacts,
}: {
  env: Env
  table: string
  owner: string | null
  /** What the report says so far. */
  words: string
  facts: Array<Evidence>
  onFacts: (facts: Array<Evidence>) => void
}) {
  const { ready } = useAssistant()
  const asking = useAsk(env)
  const { asked, busy, trouble } = asking
  if (!ready) return null
  const look = async () => {
    const done = await asking.ask({
      kind: 'add_to_report',
      asset_id: table,
      text: words.slice(0, 8000),
    })
    const found = factsSchema.safeParse(done?.result)
    if (found.success) onFacts(found.data.facts)
  }
  if (!facts.length)
    return busy ? (
      <Working asking={asking} />
    ) : asked?.state === 'done' ? (
      <Said>Ask phlo adds nothing.</Said>
    ) : (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={!words}
          onClick={() => void look()}
        >
          <SparklesIcon /> Add what phlo knows
        </Button>
        <Said as="span" tone={trouble ? 'bad' : 'quiet'}>
          {trouble ??
            (words
              ? 'Ask phlo looks at the table and its last changes.'
              : 'Say what’s wrong first.')}
        </Said>
      </div>
    )
  return (
    <div className="flex flex-col gap-1.5 rounded-lg border border-border px-3 py-2.5 text-[13px]">
      <span className="font-medium">
        <FromAsk>
          Ask phlo adds this{owner ? ` for ${ownerName(owner)}` : ''}
        </FromAsk>
      </span>
      <Lines label="What Ask phlo adds">
        {facts.map((fact) => (
          <Line
            key={fact.says}
            wraps
            mark={<Dot tone="neutral" />}
            aside={
              <span className="flex gap-3">
                <SeenAt env={env} source={fact.source} />
                <Button
                  type="button"
                  variant="link"
                  aria-label={`Leave out: ${fact.says}`}
                  onClick={() => onFacts(facts.filter((one) => one !== fact))}
                >
                  Leave out
                </Button>
              </span>
            }
          >
            {fact.says}
          </Line>
        ))}
      </Lines>
    </div>
  )
}

/** Whether someone else told of it before, so that nobody writes it twice. */
export function ReportedAlready({ env, table }: { env: Env; table: string }) {
  const zone = useTimeZone()
  const { value } = useRead(problemKey(env, 'of', table), () =>
    getProblemsOf({ data: { env, asset: table } }),
  )
  if (!value) return null
  const open = value.items.filter(
    ({ kind, ended_at: ended }) => kind === 'report' && !ended,
  )
  if (!open.length)
    return <Said>Nobody has reported anything about this table yet.</Said>
  return (
    <div className="flex flex-col gap-1">
      <Said>Reported already, and not solved:</Said>
      <Lines label="Reported already">
        {open.map(({ id, title, reporter, began_at: began }) => (
          <Line key={id} wraps mark={<Dot tone="warn" />}>
            {title}
            <span className="text-muted-foreground">
              , {reporter ? `${nameInside(reporter)}, ` : ''}
              {moment(began, zone, value.observed_at ?? began)}
            </span>
          </Line>
        ))}
      </Lines>
    </div>
  )
}
