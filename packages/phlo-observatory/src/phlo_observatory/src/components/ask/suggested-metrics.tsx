/** Metrics for one table, drafted from its columns. The ticked ones become a change. */
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { CheckIcon, SparklesIcon } from 'lucide-react'
import { addMetrics, metricIdeasSchema } from '@/lib/data/api/assistant'
import { definitionsText } from '@/lib/semantic-text'
import { useSuggestions } from '@/lib/use-suggestions'
import { cn } from '@/lib/utils'
import { errorWords, listed, tableName } from '@/lib/words'
import { useAssistant } from '@/components/ask/assistant'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import { Notice, Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import {
  Block,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
} from '@/components/ui/split'
import type { Settled, Suggestions } from '@/lib/data/api/assistant'
import type { z } from 'zod'

type Ideas = z.infer<typeof metricIdeasSchema>
type Source = { id: string; relation: string | null }

const namesOf = ({ items, splits }: Ideas) => [
  ...items.filter(({ problem }) => problem === null).map(({ name }) => name),
  ...splits.map(({ name }) => name),
]

/** What an answer suggested, and what became of it. Null when it suggested nothing. */
function roundOf({ id, asset_id: table, result, settled }: Suggestions) {
  const ideas = metricIdeasSchema.safeParse(result)
  if (!ideas.success || !table) return null
  const { items, splits } = ideas.data
  if (!items.length && !splits.length) return null
  const became = new Map(settled.map((one) => [one.item, one]))
  const left = namesOf(ideas.data).filter((name) => !became.has(name))
  return { id, table, ideas: ideas.data, became, left }
}
type Round = NonNullable<ReturnType<typeof roundOf>>

export function SuggestedMetrics({
  sources,
  shown,
  onShow,
  onClose,
}: {
  sources: Array<Source>
  /** The answer that is open. */
  shown: string | undefined
  onShow: (id: string | undefined) => void
  onClose: () => void
}) {
  const { env, ready } = useAssistant()
  const suggesting = useSuggestions(env, 'metrics', ready)
  const { asking, rounds: all, settle } = suggesting
  const [picked, setTable] = React.useState('')
  // A question that goes on from before this page was opened has its own table.
  const table = picked || (asking.busy ? (all.at(0)?.asset_id ?? '') : '')
  const rounds = all.map(roundOf).filter((round) => round !== null)
  const open = rounds.find(({ id }) => id === shown)
  // A newer answer about the same table can have all that an older one has left.
  const waiting = rounds.filter(({ table: from, left }, index) => {
    const newer = new Set(
      rounds
        .slice(0, index)
        .filter((one) => one.table === from)
        .flatMap(({ ideas }) => namesOf(ideas)),
    )
    return left.some((name) => !newer.has(name))
  })
  const done =
    asking.asked?.state === 'done' &&
    !rounds.some(({ id }) => id === asking.asked?.id)
  const suggest = async () => {
    const answer = await suggesting.ask({ kind: 'metrics', asset_id: table })
    const ideas = metricIdeasSchema.safeParse(answer?.result)
    if (
      answer &&
      ideas.success &&
      (ideas.data.items.length || ideas.data.splits.length)
    )
      onShow(answer.id)
  }
  const nameOf = (id: string) =>
    sources.find((source) => source.id === id)?.relation ?? id
  return (
    <section
      aria-label="Suggested metrics"
      className="@container flex min-w-0 flex-1 flex-col @two/page:min-h-0 @two/page:overflow-auto"
    >
      {open ? (
        <Suggested
          key={open.id}
          round={open}
          onMade={(names, change) => settle(open.id, names, change)}
          onDiscard={() => {
            void settle(open.id, open.left)
            onShow(undefined)
          }}
          onBack={() => onShow(undefined)}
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
                <Button
                  variant="outline"
                  onClick={() => void suggesting.stop()}
                >
                  Stop
                </Button>
              ) : (
                <Button disabled={!table} onClick={() => void suggest()}>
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
          {waiting.length ? (
            <>
              <ListStrip title="Suggested before">
                {waiting.length > 1 ? waiting.length : ''}
              </ListStrip>
              <PickLines label="Suggested before">
                {waiting.map(({ id, table: from, left }) => (
                  <PickLine
                    key={id}
                    mark={
                      <SparklesIcon className="size-3 text-link" aria-hidden />
                    }
                    title={nameOf(from)}
                    when={`${left.length} left`}
                    picked={false}
                    onPick={() => onShow(id)}
                  >
                    {listed(left)}
                  </PickLine>
                ))}
              </PickLines>
            </>
          ) : null}
        </>
      )}
    </section>
  )
}

function Suggested({
  round: {
    table,
    ideas: { items, splits },
    became,
    left,
  },
  onMade,
  onDiscard,
  onBack,
}: {
  round: Round
  onMade: (names: Array<string>, change: string) => Promise<void>
  onDiscard: () => void
  onBack: () => void
}) {
  const { env } = useAssistant()
  const navigate = useNavigate()
  const usable = items.filter(
    ({ name, problem, needs }) =>
      problem === null &&
      left.includes(name) &&
      needs.every((one) => left.includes(one) || became.get(one)?.live),
  )
  // Whoever took some of them already left the others out.
  const [ticked, setMetrics] = React.useState(() =>
    became.size ? [] : usable.map(({ name }) => name),
  )
  const [tickedWays, setWays] = React.useState(() =>
    became.size ? [] : splits.map(({ name }) => name),
  )
  const metrics = ticked.filter((one) =>
    usable.some(({ name }) => name === one),
  )
  const ways = tickedWays.filter((one) => left.includes(one))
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
      const needs = (
        usable.find((item) => item.name === name)?.needs ?? []
      ).filter((one) => left.includes(one))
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
      await onMade([...picked.map(({ name }) => name), ...ways], id)
      await navigate({
        to: '/changes/$changeId',
        params: { changeId: id },
        search: { env },
      })
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      // Someone can be back before the page of the change was there.
      setBusy(false)
    }
  }
  return (
    <>
      <PickHeader
        title={`Suggested from ${tableName(table)}`}
        actions={
          <>
            <Button variant="ghost" disabled={busy} onClick={onBack}>
              Back
            </Button>
            <Button
              variant="outline"
              disabled={busy || !left.length}
              onClick={onDiscard}
            >
              {became.size ? 'Discard the others' : 'Discard them'}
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
        already have.{' '}
        {became.size
          ? 'Tick the ones that you want too.'
          : 'Untick what you don’t want.'}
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
                problem={problem ?? waitsFor(needs, became)}
                made={became.get(name)}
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
                made={became.get(name)}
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

/** Why one that is divided by another cannot be taken yet. */
function waitsFor(needs: Array<string>, became: Round['became']) {
  const [first] = needs.filter((one) => {
    const what = became.get(one)
    return what && !what.live
  })
  if (!first) return null
  return became.get(first)?.change
    ? `It needs ${first}. Put the change with that live first.`
    : `It needs ${first}, which you discarded.`
}

function Choice({
  name,
  on,
  made,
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
  /** What became of it, when someone decided already. */
  made?: Settled
  onToggle: () => void
}) {
  const { env } = useAssistant()
  if (made?.change)
    return (
      <li className="flex items-start gap-2.5 border-b border-line-soft px-3 py-1.5 text-[13px]">
        <CheckIcon
          className="mt-0.5 size-4 shrink-0 text-ok-text"
          aria-hidden
        />
        <span className="min-w-0 flex-1 font-mono text-[12.5px] [overflow-wrap:anywhere]">
          {name}
        </span>
        <Link
          to="/changes/$changeId"
          params={{ changeId: made.change }}
          search={{ env }}
          className="shrink-0 text-link underline-offset-4 hover:underline"
        >
          {made.live ? 'Live' : 'In a change'}
        </Link>
      </li>
    )
  if (made) return null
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
