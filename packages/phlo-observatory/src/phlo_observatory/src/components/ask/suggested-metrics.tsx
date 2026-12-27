/** Metrics for one table, drafted from its columns. The ticked ones become a change. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { SparklesIcon } from 'lucide-react'
import { addMetrics, metricIdeasSchema } from '@/lib/data/api/assistant'
import { definitionsText } from '@/lib/semantic-text'
import { useAsk } from '@/lib/use-ask'
import { cn } from '@/lib/utils'
import { errorWords, listed, tableName } from '@/lib/words'
import { useAssistant } from '@/components/ask/assistant'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import { Notice, Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import { Block, ListPad, ListStrip, PickHeader } from '@/components/ui/split'
import type { z } from 'zod'

type Ideas = z.infer<typeof metricIdeasSchema>
type Source = { id: string; relation: string | null }

export function SuggestedMetrics({
  sources,
  onClose,
}: {
  sources: Array<Source>
  onClose: () => void
}) {
  const { env } = useAssistant()
  const asking = useAsk(env)
  const [table, setTable] = React.useState('')
  const found = metricIdeasSchema.safeParse(asking.asked?.result)
  const done = asking.asked?.state === 'done' && found.success
  return (
    <section
      aria-label="Suggested metrics"
      className="@container flex min-w-0 flex-1 flex-col @two/page:min-h-0 @two/page:overflow-auto"
    >
      {done && (found.data.items.length || found.data.splits.length) ? (
        <Suggested
          key={asking.asked?.id}
          table={table}
          ideas={found.data}
          onDiscard={asking.clear}
        />
      ) : (
        <>
          <PickHeader
            title="Suggest metrics"
            actions={
              <Button variant="outline" onClick={onClose}>
                Close
              </Button>
            }
          >
            Pick a table. Drafts come from its columns and the metrics you
            already have, and nothing is saved until you add them to a change.
          </PickHeader>
          <ListPad className="flex flex-col gap-2.5 py-3">
            <div className="flex flex-wrap items-center gap-2">
              <Select
                aria-label="Table to count from"
                className="w-full @min-[40rem]/page:w-[320px]"
                disabled={asking.busy}
                value={table}
                onValueChange={setTable}
                options={[
                  ...(table ? [] : [{ value: '', label: 'Pick a table' }]),
                  ...sources.map(({ id, relation }) => ({
                    value: id,
                    label: relation ?? id,
                  })),
                ]}
              />
              {asking.busy ? (
                <Button variant="outline" onClick={asking.stop}>
                  Stop
                </Button>
              ) : (
                <Button
                  disabled={!table}
                  onClick={() =>
                    void asking.ask({ kind: 'metrics', asset_id: table })
                  }
                >
                  <SparklesIcon /> Suggest metrics
                </Button>
              )}
            </div>
            {asking.busy ? (
              <Said>{asking.doing}…</Said>
            ) : asking.trouble ? (
              <Notice tone="bad">{asking.trouble}</Notice>
            ) : done ? (
              <Said>
                Nothing new came back for {tableName(table)}. Try another table.
              </Said>
            ) : null}
          </ListPad>
        </>
      )}
    </section>
  )
}

function Suggested({
  table,
  ideas: { items, splits },
  onDiscard,
}: {
  table: string
  ideas: Ideas
  onDiscard: () => void
}) {
  const { env } = useAssistant()
  const navigate = useNavigate()
  const usable = items.filter(({ problem }) => problem === null)
  const [metrics, setMetrics] = React.useState(() =>
    usable.map(({ name }) => name),
  )
  const [ways, setWays] = React.useState(() => splits.map(({ name }) => name))
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)

  const toggle = (name: string) =>
    setMetrics((now) => {
      if (now.includes(name)) {
        // What is divided by it goes with it.
        const gone = usable
          .filter(({ needs }) => needs.includes(name))
          .map((item) => item.name)
        return now.filter((one) => one !== name && !gone.includes(one))
      }
      const needs = usable.find((item) => item.name === name)?.needs ?? []
      return [...new Set([...now, name, ...needs])]
    })
  const picked = usable.filter(({ name }) => metrics.includes(name))
  const parts = {
    dimensions: splits
      .filter(({ name }) => ways.includes(name))
      .map(({ dimension }) => dimension),
    measures: picked.flatMap(({ measure }) => (measure ? [measure] : [])),
    metrics: picked.map(({ metric }) => metric),
  }
  const count = parts.dimensions.length + parts.metrics.length
  const add = async () => {
    setBusy(true)
    setError(null)
    try {
      const { id } = await addMetrics({
        data: { env, asset_id: table, ...parts },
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
      <PickHeader
        title={`Suggested from ${tableName(table)}`}
        actions={
          <>
            <Button variant="outline" disabled={busy} onClick={onDiscard}>
              Discard them
            </Button>
            <ActionButton
              operation="v1_semantic_metrics_add"
              disabled={busy || !count}
              onClick={() => void add()}
            >
              {busy ? 'Adding…' : `Add ${count} to a change`}
            </ActionButton>
          </>
        }
      >
        Drafted from the columns of {tableName(table)} and the metrics you
        already have. Untick what you don’t want.
      </PickHeader>
      {error ? (
        <Notice strip tone="bad">
          {error}
        </Notice>
      ) : null}
      {items.length ? (
        <>
          <ListStrip title="Metrics">
            {picked.length} of {items.length}
          </ListStrip>
          <ul className="m-0 list-none p-0">
            {items.map(({ name, description, how, problem, needs }) => (
              <Choice
                key={name}
                name={name}
                on={metrics.includes(name)}
                onToggle={() => toggle(name)}
                about={description}
                problem={problem}
                how={how}
                hint={needs.length ? `Needs ${listed(needs)}` : undefined}
              />
            ))}
          </ul>
        </>
      ) : null}
      {splits.length ? (
        <>
          <ListStrip title="Ways to split them">
            {parts.dimensions.length} of {splits.length}
          </ListStrip>
          <ul className="m-0 list-none p-0">
            {splits.map(({ name, description }) => (
              <Choice
                key={name}
                name={name}
                on={ways.includes(name)}
                about={description}
                onToggle={() =>
                  setWays((now) =>
                    now.includes(name)
                      ? now.filter((one) => one !== name)
                      : [...now, name],
                  )
                }
              />
            ))}
          </ul>
        </>
      ) : null}
      {count ? (
        <Block title="What it adds to the project">
          <pre className="m-0 overflow-x-auto rounded-md bg-sunken p-2.5 font-mono text-[12.5px] leading-5">
            {definitionsText(parts)}
          </pre>
        </Block>
      ) : null}
      <Notice strip tone="quiet" className="border-t-0">
        Metrics are reviewed as a change, the same way as models.
      </Notice>
    </>
  )
}

function Choice({
  name,
  on,
  about,
  problem = null,
  how,
  hint,
  onToggle,
}: {
  name: string
  on: boolean
  about: string
  problem?: string | null
  how?: string
  hint?: string
  onToggle: () => void
}) {
  return (
    <li className="border-b border-line-soft px-3 py-1.5">
      <CheckLine
        checked={on}
        disabled={problem !== null}
        onCheckedChange={onToggle}
        className="items-start gap-2.5 text-[13px] [&>span:last-child]:min-w-0 [&>span:last-child]:flex-1"
      >
        <span className="grid min-w-0 gap-x-4 @2xl:grid-cols-[170px_minmax(0,1fr)_minmax(0,1fr)]">
          <span className="font-mono text-[12.5px] [overflow-wrap:anywhere]">
            {name}
          </span>
          <span className={cn(problem && 'text-warn-ink')}>
            {problem ?? about}
          </span>
          {how ? (
            <span
              title={hint}
              className="font-mono text-[12.5px] [overflow-wrap:anywhere] text-muted-foreground"
            >
              {how}
            </span>
          ) : null}
        </span>
      </CheckLine>
    </li>
  )
}
