/** New models worth having, from what people keep asking or from someone's own words. */
import * as React from 'react'
import { Link, useNavigate } from '@tanstack/react-router'
import { CheckIcon, SparklesIcon } from 'lucide-react'
import { modelIdeasSchema } from '@/lib/data/api/assistant'
import { startModel } from '@/lib/data/api/changes'
import { useSuggestions } from '@/lib/use-suggestions'
import { counted, errorWords } from '@/lib/words'
import { answersFrom, useAssistant } from '@/components/ask/assistant'
import { SqlText } from '@/components/ask/sql-text'
import { ActionButton } from '@/components/phlo/action-button'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button, buttonVariants } from '@/components/ui/button'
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
    becomes: ({ ask, name }: Idea, change: string) =>
      settle(ask, [name], change),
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

export function SuggestedModels({ ideas: all }: { ideas: ModelIdeas }) {
  const { state } = useAssistant()
  const { asking, ideas } = all
  const [chosen, choose] = React.useState<string>()
  const picking = usePicked(ideas, (idea) => idea.name, chosen, choose)
  const idea = picking.row ?? (asking.busy ? undefined : ideas[0])
  return (
    <Split
      name="suggested-models"
      from="xl"
      picked={picking.row !== undefined && chosen !== undefined}
      list={
        <>
          <ListStrip title="Worth making into a model">
            {all.left || ''}
          </ListStrip>
          <PickLines label="Suggested models">
            {ideas.map((one) => (
              <PickLine
                key={one.name}
                mark={
                  one.made ? (
                    <CheckIcon className="size-3 text-ok-text" aria-hidden />
                  ) : (
                    <SparklesIcon className="size-3 text-link" aria-hidden />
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
          <ListPad className="flex flex-col gap-3 py-2.5 text-[13px]">
            {asking.busy ? (
              <div className="flex items-center gap-3">
                <Said as="span">{asking.doing}…</Said>
                <Button variant="link" onClick={all.stop}>
                  Stop
                </Button>
              </div>
            ) : asking.trouble ? (
              <Notice tone="bad">{asking.trouble}</Notice>
            ) : ideas.length ? (
              <Said>
                {all.from
                  ? `Found in what people asked over the last ${all.from.days} days`
                  : 'Drafted from the tables you have'}
                , by {answersFrom(state)}.
              </Said>
            ) : asking.asked ? (
              <Said>There is nothing left to look at.</Said>
            ) : null}
            <Describe busy={asking.busy} onAsk={all.start} />
            <div className="flex flex-wrap gap-2">
              {!asking.busy ? (
                <Button variant="outline" onClick={() => all.start()}>
                  <SparklesIcon />{' '}
                  {all.left ? 'Suggest others' : 'Suggest models'}
                </Button>
              ) : null}
              <Button variant="ghost" onClick={all.close}>
                Close
              </Button>
            </div>
          </ListPad>
        </>
      }
      detail={
        idea ? (
          <IdeaPane
            key={idea.name}
            idea={idea}
            onMade={(change) => all.becomes(idea, change)}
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
        placeholder="Or describe the table you need, such as sales for each city and week"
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
  onMade,
  onAside,
  ...steps
}: Steps & {
  idea: Idea
  onMade: (change: string) => Promise<void>
  onAside: () => void
}) {
  const { env } = useAssistant()
  const navigate = useNavigate()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const change = async () => {
    setBusy(true)
    setError(null)
    try {
      const { id } = await startModel({
        data: {
          env,
          name: idea.name,
          sql: idea.sql,
          note: idea.why,
          origin: 'a suggestion',
          columns: Object.fromEntries(
            idea.columns.map(({ name, text }) => [name, text]),
          ),
        },
      })
      await onMade(id)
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
              <ActionButton
                operation="v1_change_new_model"
                disabled={busy}
                onClick={() => void change()}
              >
                {busy ? 'Starting…' : 'Start a change'}
              </ActionButton>
            </>
          )
        }
      >
        {idea.times
          ? `${counted(idea.people, 'person', 'people')} asked this ${counted(idea.times, 'time')} in ${idea.days} days. As a table it is worked out once.`
          : idea.why}
      </PickHeader>
      {error ? (
        <Notice strip tone="bad">
          {error}
        </Notice>
      ) : null}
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
      ) : (
        <Notice strip tone="quiet">
          Nothing is saved yet. A change is tried on a copy and reviewed before
          it goes live, like any other.
        </Notice>
      )}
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
