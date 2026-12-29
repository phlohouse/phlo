/** New models worth having, from what people keep asking or in someone's own words, ticked into one change. */
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { CheckIcon, SparklesIcon } from 'lucide-react'
import { modelIdeasSchema } from '@/lib/data/api/assistant'
import { mostModels, runChange, startModel } from '@/lib/data/api/changes'
import { changeTitle, nowWords, tableOf } from '@/lib/changes'
import { useSuggestions } from '@/lib/use-suggestions'
import { counted, errorWords, listed, number } from '@/lib/words'
import { answersFrom, useAssistant } from '@/components/ask/assistant'
import { SqlText } from '@/components/ask/sql-text'
import { useInto } from '@/components/changes/which-change'
import { ActionButton } from '@/components/phlo/action-button'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button, buttonVariants } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { Facts } from '@/components/ui/facts'
import { Textarea } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import {
  Block,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import type { Steps } from '@/components/activity/cause'
import type { Settled, Suggestions } from '@/lib/data/api/assistant'
import type { Into } from '@/components/changes/which-change'
import type { z } from 'zod'

type Idea = z.infer<typeof modelIdeasSchema>['items'][number] & {
  /** The answer that it came with. */
  ask: string
  days: number
  /** The change that it became. */
  made: Settled | null
}

/** Every idea once, the open ones first. Answers of which nothing is open any more are left out. */
export function ideasOf(rounds: Array<Suggestions>): Array<Idea> {
  const ideas = new Map<string, Idea>()
  const gone = new Set<string>()
  for (const { id, result, settled } of rounds) {
    const answer = modelIdeasSchema.safeParse(result)
    if (!answer.success) continue
    const { items, days } = answer.data
    const became = new Map(settled.map((one) => [one.item, one]))
    if (items.every(({ name }) => became.has(name))) {
      for (const { name } of items) gone.add(name)
      continue
    }
    for (const item of items) {
      const known = ideas.get(item.name)
      const what = became.get(item.name)
      const made = what?.change ? what : null
      if (known) {
        // It was suggested again after it was made.
        if (made && !known.made) ideas.set(item.name, { ...known, made })
      } else if (what && !made) gone.add(item.name)
      else if (!gone.has(item.name))
        ideas.set(item.name, { ...item, ask: id, days, made })
    }
  }
  const all = [...ideas.values()]
  return [
    ...all.filter(({ made }) => !made),
    ...all.filter(({ made }) => made !== null),
  ]
}

/** Asks for ideas, and keeps them until someone has made them or put them aside. */
export function useModelIdeas(open: boolean, setOpen: (open: boolean) => void) {
  const { env, ready } = useAssistant()
  const allowed = useActionPermission('v1_change_new_model').allowed
  const suggesting = useSuggestions(env, 'models', ready && allowed)
  const { rounds, settle } = suggesting
  const ideas = React.useMemo(() => ideasOf(rounds), [rounds])
  const answer = modelIdeasSchema.safeParse(rounds.at(0)?.result)
  return {
    asking: suggesting.asking,
    ideas,
    /** How many nobody has decided about. */
    left: ideas.filter(({ made }) => !made).length,
    open,
    ready: ready && allowed,
    /** How many questions the ideas came from, and over how many days. */
    from: answer.success && answer.data.asked ? answer.data : null,
    start: (text?: string) => {
      setOpen(true)
      void suggesting.ask({ kind: 'models', ...(text ? { text } : {}) })
    },
    stop: () => void suggesting.stop(),
    show: () => setOpen(true),
    putAside: ({ ask, name }: Idea) => void settle(ask, [name]),
    /** They are kept with this change from now on, in it or left out of it. */
    becomes: async (made: Array<Idea>, change: string) => {
      const asks = new Set(made.map(({ ask }) => ask))
      await Promise.all(
        [...asks].map((id) =>
          settle(
            id,
            made.flatMap(({ ask, name }) => (ask === id ? name : [])),
            change,
          ),
        ),
      )
    },
    close: () => setOpen(false),
  }
}
export type ModelIdeas = ReturnType<typeof useModelIdeas>

export function SuggestModels({ ideas }: { ideas: ModelIdeas }) {
  return ideas.ready ? (
    <div className="flex flex-wrap items-center gap-2">
      {ideas.left ? (
        <Button onClick={ideas.show}>
          See {counted(ideas.left, 'suggestion')}
        </Button>
      ) : null}
      <Button variant="outline" onClick={() => ideas.start()}>
        <SparklesIcon /> {ideas.left ? 'Suggest others' : 'Suggest models'}
      </Button>
      <Button variant="ghost" onClick={ideas.show}>
        Describe one yourself
      </Button>
    </div>
  ) : null
}

const textOf = ({ name, sql, why, columns }: Idea) => ({
  name,
  sql,
  note: why,
  columns: Object.fromEntries(
    columns.map((column) => [column.name, column.text]),
  ),
})

/** Puts the ticked ones in one change, which keeps the others of the same answers too. */
function usePutTogether(all: ModelIdeas, ticked: Array<Idea>, into: Into) {
  const { env } = useAssistant()
  const navigate = useNavigate()
  const mayTry = useActionPermission('v1_change_try').allowed
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const put = async () => {
    const [first, ...others] = ticked
    const names = new Set(ticked.map(({ name }) => name))
    const asks = new Set(ticked.map(({ ask }) => ask))
    const beside = all.ideas.filter(
      ({ ask, name, made }) => !made && asks.has(ask) && !names.has(name),
    )
    setBusy(true)
    setError(null)
    try {
      const change = await startModel({
        data: {
          env,
          ...textOf(first),
          origin: 'a suggestion',
          also: others.map(textOf),
          left_out: beside.slice(0, mostModels).map(textOf),
          into: into.into,
        },
      })
      const held = new Set([
        ...names,
        ...change.left_out.map(({ model }) => model),
      ])
      into.pick(null)
      await all.becomes(
        all.ideas.filter(({ name, made }) => !made && held.has(name)),
        change.id,
      )
      // Its page says it when it can't be tried now.
      if (mayTry)
        await runChange({
          data: { env, id: change.id, what: 'try' },
        }).catch(() => undefined)
      await navigate({
        to: '/changes/$changeId',
        params: { changeId: change.id },
        search: { env },
      })
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      // Someone can be back before the page of the change was there.
      setBusy(false)
    }
  }
  return { busy, error, put, mayTry }
}

/** The open changes that the ticked ones can join. One at most is picked. */
function Together({ into }: { into: Into }) {
  if (!into.open.length) return null
  return (
    <>
      <ListStrip title="Together with a change you have">
        {number(into.open.length)} open
      </ListStrip>
      <PickLines label="Open changes">
        {into.open.map((change) => {
          const on = into.into === change.id
          const pick = () => into.pick(on ? null : change.id)
          return (
            <PickLine
              key={change.id}
              mark={
                <Tick
                  label={`Together with ${changeTitle(change)}`}
                  on={on}
                  onTick={pick}
                />
              }
              title={changeTitle(change)}
              picked={false}
              onPick={pick}
            >
              {listed(change.models.map(({ model }) => tableOf(model)))}.{' '}
              {nowWords(change).words}
            </PickLine>
          )
        })}
      </PickLines>
    </>
  )
}

/** Above the line's own button, which opens the line. */
const Tick = ({
  label,
  on,
  onTick,
}: {
  label: string
  on: boolean
  onTick: () => void
}) => (
  <Checkbox
    aria-label={label}
    className="relative z-[1] size-3.5"
    checked={on}
    onCheckedChange={onTick}
  />
)

/** What happens to the ticked ones, and the button for it. */
function PutTogether({
  all,
  ticked,
  into,
}: {
  all: ModelIdeas
  ticked: Array<Idea>
  into: Into
}) {
  const { busy, error, put, mayTry } = usePutTogether(all, ticked, into)
  const joined = into.open.find(({ id }) => id === into.into)
  const count = ticked.length + (joined?.models.length ?? 0)
  const tooMany =
    count > mostModels ? `One change can hold ${mostModels} models.` : null
  const words = !ticked.length
    ? 'Tick what you want in a change'
    : count > 1
      ? `Put these ${number(count)} in one change`
      : 'Put it in a change'
  return (
    <>
      <Together into={into} />
      <ListPad className="flex flex-col items-start gap-2 py-3">
        <ActionButton
          operation="v1_change_new_model"
          disabled={busy || !ticked.length || tooMany !== null}
          onClick={() => void put()}
        >
          {busy ? 'Starting…' : words}
        </ActionButton>
        <Said tone="bad">{error ?? tooMany}</Said>
        <Said>
          {mayTry
            ? 'They are built together on a private copy straight away. '
            : 'Someone who may run them tries them together. '}
          Nothing goes live. A suggestion that you don’t tick is kept too.
        </Said>
      </ListPad>
    </>
  )
}

/** How far the drafting is, or where the suggestions come from. */
function HowFar({
  ideas: { asking, ideas, from, stop },
}: {
  ideas: ModelIdeas
}) {
  const { state } = useAssistant()
  if (asking.busy)
    return (
      <div className="flex items-center gap-3">
        <Said as="span">{asking.doing}…</Said>
        <Button variant="link" onClick={stop}>
          Stop
        </Button>
      </div>
    )
  if (asking.trouble) return <Notice tone="bad">{asking.trouble}</Notice>
  if (ideas.length)
    return (
      <Said>
        {from
          ? `Found in what people asked over the last ${from.days} days`
          : 'Drafted from the tables you have'}
        , by {answersFrom(state)}.
      </Said>
    )
  return asking.asked ? <Said>There is nothing left to look at.</Said> : null
}

export function SuggestedModels({ ideas: all }: { ideas: ModelIdeas }) {
  const { env } = useAssistant()
  const { asking, ideas } = all
  const [chosen, choose] = React.useState<string>()
  const [marked, mark] = React.useState<ReadonlySet<string>>(new Set())
  const picking = usePicked(ideas, (idea) => idea.name, chosen, choose)
  const idea = picking.row ?? (asking.busy ? undefined : ideas[0])
  const into = useInto(env)
  const open = ideas.filter(({ made }) => !made)
  const ticked = open.filter(({ name }) => marked.has(name))
  const tick = (name: string) =>
    mark((before) => {
      const after = new Set(before)
      if (!after.delete(name)) after.add(name)
      return after
    })
  return (
    <Split
      name="suggested-models"
      picked={picking.row !== undefined && chosen !== undefined}
      list={
        <>
          <ListStrip title="Worth making into a model">
            {open.length
              ? `${number(ticked.length)} of ${number(open.length)} ticked`
              : null}
          </ListStrip>
          <PickLines label="Suggested models">
            {ideas.map((one) => (
              <PickLine
                key={one.name}
                mark={
                  one.made ? (
                    <CheckIcon className="size-3 text-ok-text" aria-hidden />
                  ) : (
                    <Tick
                      label={one.name}
                      on={marked.has(one.name)}
                      onTick={() => tick(one.name)}
                    />
                  )
                }
                title={one.name}
                when={
                  one.made
                    ? madeWords(one.made)
                    : one.times
                      ? counted(one.times, 'time')
                      : undefined
                }
                picked={one.name === idea?.name}
                onPick={() => choose(one.name)}
              >
                {one.why}
              </PickLine>
            ))}
          </PickLines>
          {open.length ? (
            <PutTogether all={all} ticked={ticked} into={into} />
          ) : null}
          <ListPad
            className={
              open.length
                ? 'flex flex-col gap-3 border-t border-line py-3'
                : 'flex flex-col gap-3 py-3'
            }
          >
            <HowFar ideas={all} />
            <Describe busy={asking.busy} onAsk={all.start} />
          </ListPad>
        </>
      }
      detail={
        idea ? (
          <IdeaPane
            key={idea.name}
            idea={idea}
            on={marked.has(idea.name)}
            onTick={() => tick(idea.name)}
            onAside={() => {
              all.putAside(idea)
              choose(undefined)
            }}
            previous={picking.previous}
            next={picking.next}
            onBack={() => choose(undefined)}
          />
        ) : undefined
      }
    />
  )
}

/** Above the suggestions: ask for more, or go back to the models. */
export function SuggestedActions({ ideas }: { ideas: ModelIdeas }) {
  return (
    <>
      <Button variant="outline" onClick={ideas.close}>
        Close
      </Button>
      {ideas.asking.busy ? null : (
        <Button variant="outline" onClick={() => ideas.start()}>
          <SparklesIcon /> {ideas.left ? 'Suggest others' : 'Suggest models'}
        </Button>
      )}
    </>
  )
}

const madeWords = ({ live }: Settled) => (live ? 'Live' : 'In a change')

function Describe({
  busy,
  onAsk,
}: {
  busy: boolean
  onAsk: (text: string) => void
}) {
  const [text, setText] = React.useState('')
  return (
    <form
      className="flex flex-col items-start gap-2"
      onSubmit={(event) => {
        event.preventDefault()
        if (busy || !text.trim()) return
        onAsk(text.trim())
        setText('')
      }}
    >
      <Textarea
        aria-label="Describe a table yourself"
        placeholder="Describe the table you need, such as sales for each city and week"
        rows={2}
        maxLength={8000}
        className="text-[13px]"
        value={text}
        onChange={(event) => setText(event.target.value)}
      />
      <Button type="submit" variant="outline" disabled={busy || !text.trim()}>
        Draft it
      </Button>
    </form>
  )
}

function IdeaPane({
  idea,
  on,
  onTick,
  onAside,
  ...steps
}: Steps & {
  idea: Idea
  on: boolean
  onTick: () => void
  onAside: () => void
}) {
  const { env } = useAssistant()
  return (
    <>
      <PickHeader
        title={idea.name}
        code
        {...steps}
        actions={
          idea.made?.change ? (
            <Link
              to="/changes/$changeId"
              params={{ changeId: idea.made.change }}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Open its change
            </Link>
          ) : (
            <>
              <Button variant="outline" onClick={onAside}>
                Not useful
              </Button>
              <Button
                variant={on ? 'outline' : 'default'}
                aria-pressed={on}
                onClick={onTick}
              >
                {on ? 'Untick it' : 'Tick it'}
              </Button>
            </>
          )
        }
      >
        {idea.times
          ? `${counted(idea.people, 'person', 'people')} asked this ${counted(idea.times, 'time')} in ${idea.days} days. As a table it is worked out once.`
          : idea.why}
      </PickHeader>
      {idea.made ? (
        <Notice strip tone="ok">
          {idea.made.live
            ? 'You made this one, and it is live.'
            : 'You made this one. It is kept as a change, and is not live yet.'}
        </Notice>
      ) : idea.problem ? (
        <Notice strip tone="warn">
          The query engine does not take it yet: {idea.problem}
        </Notice>
      ) : null}
      <Block title="Its SQL" flush>
        <SqlText className="border-t border-line-soft">{idea.sql}</SqlText>
      </Block>
      {idea.columns.length ? (
        <Block title="Its columns" flush>
          <DataTable
            label="Its columns"
            frameless
            rows={idea.columns}
            rowKey={(column) => column.name}
            columns={[
              {
                key: 'name',
                head: 'Column',
                kind: 'code',
                cell: (column) => column.name,
              },
              {
                key: 'about',
                head: 'What it is',
                wrap: true,
                cell: (column) => column.text,
              },
            ]}
          />
        </Block>
      ) : null}
      {idea.checks.length ? (
        <Block title="Worth checking">
          <ul className="m-0 flex list-disc flex-col gap-1 pl-4">
            {idea.checks.map((check) => (
              <li key={check}>{check}</li>
            ))}
          </ul>
        </Block>
      ) : null}
      <Block title="Where it comes from">
        <Facts
          keyWidth={110}
          items={[
            [
              'Built from',
              <span key="from" className="font-mono text-[12.5px]">
                {idea.built_from.join(', ')}
              </span>,
            ],
          ]}
        />
      </Block>
    </>
  )
}
