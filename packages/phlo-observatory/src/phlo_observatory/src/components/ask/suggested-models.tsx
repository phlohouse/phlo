/** New models worth having, from what people keep asking or from someone's own words. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { SparklesIcon } from 'lucide-react'
import { modelIdeasSchema } from '@/lib/data/api/assistant'
import { startModel } from '@/lib/data/api/changes'
import { useAsk } from '@/lib/use-ask'
import { counted, errorWords } from '@/lib/words'
import { answersFrom, useAssistant } from '@/components/ask/assistant'
import { SqlText } from '@/components/ask/sql-text'
import { ActionButton } from '@/components/phlo/action-button'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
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
import type { z } from 'zod'

type Idea = z.infer<typeof modelIdeasSchema>['items'][number]

/** Asks for ideas, and keeps the ones that nobody has put aside. */
export function useModelIdeas() {
  const { env, ready } = useAssistant()
  const allowed = useActionPermission('v1_change_new_model').allowed
  const asking = useAsk(env)
  const [open, setOpen] = React.useState(false)
  // Ideas from more than one question stay beside each other.
  const [kept, setKept] = React.useState<Array<Idea>>([])
  const [aside, setAside] = React.useState<Array<string>>([])
  const answer = modelIdeasSchema.safeParse(asking.asked?.result)
  const found = answer.success ? answer.data : null
  const fresh = found?.items ?? []
  const ideas = [
    ...fresh,
    ...kept.filter(({ name }) => !fresh.some((one) => one.name === name)),
  ].filter(({ name }) => !aside.includes(name))
  return {
    asking,
    ideas,
    open,
    ready: ready && allowed,
    /** How many questions the ideas came from, and over how many days. */
    from: found?.asked ? found : null,
    start: (text?: string) => {
      setKept(ideas)
      setAside([])
      setOpen(true)
      void asking.ask({ kind: 'models', ...(text ? { text } : {}) })
    },
    describe: () => setOpen(true),
    putAside: (name: string) => setAside((all) => [...all, name]),
    close: () => {
      asking.stop()
      setKept([])
      setAside([])
      setOpen(false)
    },
  }
}
export type ModelIdeas = ReturnType<typeof useModelIdeas>

export function SuggestModels({ ideas }: { ideas: ModelIdeas }) {
  return ideas.ready ? (
    <div className="flex flex-wrap items-center gap-2">
      <Button variant="outline" onClick={() => ideas.start()}>
        <SparklesIcon /> Suggest models
      </Button>
      <Button variant="ghost" onClick={ideas.describe}>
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
            {ideas.length || ''}
          </ListStrip>
          <PickLines label="Suggested models">
            {ideas.map((one) => (
              <PickLine
                key={one.name}
                mark={<SparklesIcon className="size-3 text-link" aria-hidden />}
                title={one.name}
                when={one.times ? counted(one.times, 'time') : undefined}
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
                <Button variant="link" onClick={asking.stop}>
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
                  {ideas.length ? 'Suggest others' : 'Suggest models'}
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
            days={all.from?.days ?? 30}
            onAside={() => {
              all.putAside(idea.name)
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
  days,
  onAside,
  ...steps
}: Steps & { idea: Idea; days: number; onAside: () => void }) {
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
        title={idea.name}
        code
        {...steps}
        actions={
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
        }
      >
        {idea.times
          ? `${counted(idea.people, 'person', 'people')} asked this ${counted(idea.times, 'time')} in ${days} days. As a table it is worked out once.`
          : idea.why}
      </PickHeader>
      {error ? (
        <Notice strip tone="bad">
          {error}
        </Notice>
      ) : null}
      {idea.problem ? (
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
