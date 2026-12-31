/** Flo: a chat beside any page, that looks things up and offers to do things. */
import * as React from 'react'
import { Link, useNavigate, useRouterState } from '@tanstack/react-router'
import {
  ArrowUpIcon,
  ChartNoAxesColumnIcon,
  CodeIcon,
  DatabaseIcon,
  FileCodeIcon,
  GlobeIcon,
  HistoryIcon,
  Maximize2Icon,
  MessageCircleIcon,
  PanelRightIcon,
  SearchIcon,
  SparklesIcon,
  SquareIcon,
  SquarePenIcon,
  Trash2Icon,
  WaypointsIcon,
  WorkflowIcon,
  WrenchIcon,
  XIcon,
} from 'lucide-react'
import {
  askAssistant,
  chatPartsSchema,
  deleteChat,
  getChat,
  getChats,
} from '@/lib/data/api/assistant'
import { isRestarting } from '@/lib/data/api/client'
import { keepChat, keptChat } from '@/lib/kept-chat'
import { markNames } from '@/lib/table-links'
import { dayAndClock, moment, useTimeZone } from '@/lib/time'
import { newAskId, useAsk } from '@/lib/use-ask'
import { useFollowEnd } from '@/lib/use-follow-end'
import { useNarrow } from '@/lib/use-narrow'
import { readAgain, useRead } from '@/lib/use-read'
import { sized } from '@/lib/sizes'
import { cn } from '@/lib/utils'
import { counted, errorWords, tableName } from '@/lib/words'
import { useAssistant } from '@/components/ask/assistant'
import { OfferCard, Restarting } from '@/components/ask/offers'
import { PageButtons, usePageOpener } from '@/components/ask/pages'
import { useOpenPaths } from '@/lib/panes/context'
import { SetupDialog, useAssistantChoices } from '@/components/ask/setup'
import { SqlText } from '@/components/ask/sql-text'
import { Markdown } from '@/components/notebooks/markdown'
import { WorkBar } from '@/components/work/bar'
import { AwayStrip } from '@/components/phlo/away'
import { PageHeader } from '@/components/phlo/page'
import { Button, buttonVariants } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { Heading } from '@/components/ui/heading'
import { ResizeLine } from '@/components/ui/resize'
import { SideList } from '@/components/ui/side'
import {
  Bubble,
  Marker,
  Message,
  MessageContent,
} from '@/components/ui/message'
import { Notice, Said } from '@/components/ui/notice'
import { Textarea } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Kbd } from '@/components/ui/separator'
import { IfPage } from '@/components/phlo/if-page'
import type { Kept } from '@/components/ask/pages'
import type { Ask, AskAbout, ChatParts } from '@/lib/data/api/assistant'
import type { Asking } from '@/lib/use-ask'
import type { Env } from '@/lib/data/types'

const stepIcons = {
  search: SearchIcon,
  table: DatabaseIcon,
  lineage: WaypointsIcon,
  metrics: ChartNoAxesColumnIcon,
  run: WorkflowIcon,
  query: CodeIcon,
  file: FileCodeIcon,
  web: GlobeIcon,
  offer: WrenchIcon,
  said: MessageCircleIcon,
}

/** The address of a page without what the model has elsewhere, or can't use. */
function asShown(href: string) {
  const { pathname, searchParams } = new URL(href, 'http://page.invalid')
  for (const key of ['env', 'sql']) searchParams.delete(key)
  const search = searchParams.toString()
  return `${pathname}${search && `?${search}`}`.slice(0, 1000)
}

/** What the page beside the chat is about, as the chat takes it along. */
function usePageAbout(): { about: AskAbout; name: string } | null {
  const { chosen, sql } = useAssistant()
  const on = useRouterState({
    select: (state) => {
      const { params, search, routeId } = state.matches.at(-1) ?? {}
      const has = { ...search, ...params } as Record<string, unknown>
      const text = (key: string) =>
        typeof has[key] === 'string' ? has[key] : undefined
      return JSON.stringify({
        table: text('assetId') ?? text('model') ?? text('table'),
        run: text('runId') ?? text('run'),
        query: routeId === '/_app/query',
      })
    },
  })
  return React.useMemo(() => {
    const page = JSON.parse(on) as {
      table?: string
      run?: string
      query: boolean
    }
    const about = chosen ?? { table: page.table, run: page.run }
    if (about.run) return { about: { run: about.run }, name: 'this run' }
    if (about.problem)
      return { about: { problem: about.problem }, name: 'this problem' }
    if (about.table)
      return { about: { table: about.table }, name: tableName(about.table) }
    if (about.sql) return { about: { sql: about.sql }, name: 'your query' }
    if (!page.query) return null
    return {
      // Read when it is asked, since people go on typing.
      get about() {
        return sql.current.trim() ? { sql: sql.current } : {}
      },
      name: 'your query',
    }
  }, [chosen, on, sql])
}

/** Lines of text get hard to read when they are as wide as the whole page. */
const column = (full: boolean) => full && 'mx-auto w-full max-w-3xl'

/** Opens and closes the chat with ⌘J or Ctrl+J. */
function useChatKey() {
  const { shows, open, setOpen, full, leave } = useAssistant()
  React.useEffect(() => {
    if (!shows) return
    const onKey = (event: KeyboardEvent) => {
      if (
        !(event.metaKey || event.ctrlKey) ||
        event.key.toLowerCase() !== 'j' ||
        document.querySelector('[role="dialog"]')
      )
        return
      event.preventDefault()
      if (full) leave(false)
      else setOpen(!open)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [shows, open, setOpen, full, leave])
}

/** The chat beside a page, or as the page itself. It is the same one, so it goes on in both. */
export function ChatPanel() {
  const { env, state, shows, open, setOpen, full, leave } = useAssistant()
  const close = () => (full ? leave(false) : setOpen(false))
  useChatKey()
  // It stays in place while it is closed, so that the chat goes on where it was.
  return shows || open ? (
    <section
      aria-label="Ask Flo"
      {...(full ? { role: 'main', id: 'main-content', tabIndex: -1 } : {})}
      hidden={!open && !full}
      className={cn(
        'fixed inset-0 z-50 min-h-0 flex-col bg-card outline-none lg:rounded-xl lg:border lg:border-border-card',
        full
          ? 'lg:static lg:z-auto lg:my-2 lg:mr-2 lg:min-w-0 lg:flex-1 lg:overflow-hidden'
          : 'lg:inset-y-2 lg:right-2 lg:left-auto lg:w-(--sized) lg:shadow-dialog lg:[--beside:1rem] min-[87.5rem]:relative min-[87.5rem]:inset-auto min-[87.5rem]:z-auto min-[87.5rem]:my-2 min-[87.5rem]:mr-2 min-[87.5rem]:shrink-0 min-[87.5rem]:shadow-none min-[87.5rem]:[--beside:560px]',
        open || full ? 'flex' : 'hidden',
      )}
      style={sized('chat', {
        least: '320px',
        usual: '400px',
        // Beside the page it leaves the page some room. Over the page it leaves the menu.
        most: 'calc(100vw - var(--menu-width) - var(--beside, 0px))',
      })}
    >
      <Edge env={env} full={full} />
      {state?.chat?.ready ? (
        <Chat key={env} env={env} open={open || full} onClose={close} />
      ) : (
        <>
          <Top onClose={close} />
          <NoChatYet env={env} />
        </>
      )}
      {full ? <WorkBar env={env} /> : null}
    </section>
  ) : null
}

/** As a page it says when nothing answers. Beside one it can be made wider. */
function Edge({ env, full }: { env: Env; full: boolean }) {
  return full ? (
    <AwayStrip env={env} />
  ) : (
    <ResizeLine
      name="chat"
      label="Width of Flo"
      sizes="from-left-edge"
      className="lg:block min-[87.5rem]:-left-[9px]"
    />
  )
}

/** What is there in place of a chat. */
function NoChatYet({ env }: { env: Env }) {
  const { state, error, full } = useAssistant()
  return (
    <div className={cn(column(full))}>
      {state ? (
        <NobodyAnswers env={env} why={state.chat?.why ?? null} />
      ) : (
        // It was open when the page was loaded again, so it keeps its place until phlo answers.
        <Said className="p-3" tone={error ? 'bad' : undefined}>
          {error ?? 'Opening the chat…'}
        </Said>
      )}
    </div>
  )
}

/** Why nobody answers here yet, and the way to someone who does. */
function NobodyAnswers({ env, why }: { env: Env; why: string | null }) {
  const [open, setOpen] = React.useState(false)
  // Only someone who may choose who answers gets an answer to this.
  const choices = useAssistantChoices(env)
  const mayChoose = choices.value !== null
  return (
    <div className="flex flex-col items-start gap-3 p-3 text-[13px] leading-normal">
      {why ? (
        <Notice tone="warn" className="self-stretch">
          {why}
        </Notice>
      ) : (
        <>
          <p className="m-0">
            The chat isn’t set up yet. It needs a model from a company, such as
            OpenAI or Claude, and a key from there. The model on your own server
            goes on writing SQL and drafts.
          </p>
          <p className="m-0 text-muted-foreground">
            In the chat you can ask about your data in your own words. Flo looks
            up the tables, runs and metrics that you may see, and shows the SQL.
          </p>
        </>
      )}
      {mayChoose ? (
        <Button onClick={() => setOpen(true)}>Set up the chat</Button>
      ) : choices.pending ? null : (
        <p className="m-0">An admin can set it up, in Settings.</p>
      )}
      {open ? (
        <SetupDialog env={env} step="chat" onClose={() => setOpen(false)} />
      ) : null}
    </div>
  )
}

function Top({
  children,
  onClose,
}: {
  children?: React.ReactNode
  onClose: () => void
}) {
  const { full, fill, leave } = useAssistant()
  const page = usePageAbout()
  const buttons = (
    <>
      {children}
      {/* A phone always gives the chat the whole screen. */}
      <Button
        variant="ghost"
        size="icon"
        className="hidden lg:inline-flex"
        aria-label={full ? 'Put it beside a page' : 'Open as a page'}
        title={full ? 'Put it beside a page' : 'Open as a page'}
        onClick={() => (full ? leave(true) : fill(page && { ...page.about }))}
      >
        {full ? <PanelRightIcon /> : <Maximize2Icon />}
      </Button>
      <Button
        variant="ghost"
        size="icon"
        aria-label="Close"
        title="Close"
        onClick={onClose}
      >
        <XIcon />
      </Button>
    </>
  )
  return full ? (
    <PageHeader
      title={
        <span className="flex items-center gap-2.5">
          <SparklesIcon className="size-4 text-link" aria-hidden />
          Flo
        </span>
      }
      actions={buttons}
      className="flex-nowrap"
    />
  ) : (
    <header className="flex min-h-[42px] shrink-0 items-center gap-1 border-b border-line py-1 pr-2 pl-3">
      <SparklesIcon className="mr-1.5 size-4 text-link" aria-hidden />
      <Heading level={2} className="mr-auto">
        Flo
      </Heading>
      {buttons}
    </header>
  )
}

/**
 * Keeps the chat that is open in the address of its own page, so that loading the page again,
 * a bookmark or the Back button brings it back. Beside another page this browser tab keeps it.
 * Gives why a chat from there did not open.
 */
function useChatKept(
  env: Env,
  open: boolean,
  chat: string | undefined,
  show: (id: string) => Promise<void>,
) {
  const { full, owner } = useAssistant()
  const navigate = useNavigate()
  const address = useRouterState({
    select: (state) => {
      const search = state.matches.at(-1)?.search as
        { chat?: string } | undefined
      return full ? search?.chat : undefined
    },
  })
  const seen = React.useRef<string | undefined>(undefined)
  const first = React.useRef(true)
  const [opening, setOpening] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const shows = React.useRef(show)
  shows.current = show
  React.useEffect(() => {
    // Nobody sees a closed chat, so what this tab had is read once it opens.
    if (!open) return
    const kept = first.current ? keptChat(owner).chat : undefined
    first.current = false
    const moved = seen.current !== address
    seen.current = address
    const wanted = moved && address ? address : kept
    if (wanted && wanted !== chat) {
      setError(null)
      setOpening(wanted)
      void shows
        .current(wanted)
        .catch((reason: unknown) => setError(errorWords(reason)))
        .finally(() => setOpening((now) => (now === wanted ? null : now)))
    } else if (full && !opening && address !== chat)
      void navigate({ to: '/ask', search: { env, chat }, replace: true })
  }, [open, full, address, chat, opening, env, owner, navigate])
  React.useEffect(() => {
    if (!chat) return
    setError(null)
    keepChat(owner, { chat })
  }, [chat, owner])
  return {
    opening: opening !== null,
    error,
    /** A new chat begins, so the page goes on with none when it is loaded again. */
    letGo: () => {
      setError(null)
      keepChat(owner, { chat: undefined })
    },
  }
}

function Chat({
  env,
  open,
  onClose,
}: {
  env: Env
  open: boolean
  onClose: () => void
}) {
  const asking = useAsk(env)
  // The questions before the one that is being answered, or was answered last.
  const [before, setBefore] = React.useState<Array<Ask>>([])
  const [text, setText] = React.useState('')
  const [sent, setSent] = React.useState<string | null>(null)
  const [listing, setListing] = React.useState(false)
  // It holds for this chat only, and a new one asks again.
  const [approveAll, setApproveAll] = React.useState(false)
  // What was done and that the chat has not gone on from yet.
  const [done, setDone] = React.useState<Array<Done>>([])
  // The one that phlo would not go on from. Its card can be used again.
  const [refused, setRefused] = React.useState<Done | null>(null)
  const opener = usePageOpener(env)
  // The answer whose page did not open, for what is on the one that someone has open.
  const [kept, setKept] = React.useState<{ id: string; why: Kept } | null>(null)
  const { asked } = asking
  const all = asked ? [...before, asked] : before
  const chat = all.at(-1)?.chat ?? undefined

  const start = () => {
    wanted.current = null
    letGo()
    asking.stop()
    setBefore([])
    setSent(null)
    setApproveAll(false)
    setListing(false)
    setDone([])
    setKept(null)
  }
  /** Begins an answer, and opens the page that it ends with. */
  const answer = async (begin: () => Promise<Ask>) => {
    opener.begin()
    setKept(null)
    const last = await asking.run(begin)
    const parts = chatPartsSchema.safeParse(last?.result ?? {})
    if (!last || !parts.success) return
    const why = await opener.end(parts.data.pages)
    if (why) setKept({ id: last.id, why })
  }
  const ask = async (words: string, about: AskAbout) => {
    if (asking.busy || !words.trim()) return
    wanted.current = null
    setBefore(all)
    setSent(words)
    setText('')
    setListing(false)
    let went = false
    const id = newAskId()
    await answer(async () => {
      const first = await askAssistant({
        data: {
          env,
          ask: {
            id,
            kind: 'chat',
            text: words,
            chat,
            about,
            approve_all: approveAll,
          },
        },
      })
      went = true
      setSent(null)
      return first
    })
    // It never arrived, so people keep what they wrote.
    if (!went) {
      setSent(null)
      setText((now) => now || words)
    }
  }
  const goOn = async (after: Done) => {
    setBefore(all)
    setRefused(null)
    const id = newAskId()
    await answer(async () => {
      try {
        return await askAssistant({
          data: {
            env,
            ask: { id, kind: 'chat', chat, after, approve_all: approveAll },
          },
        })
      } catch (reason) {
        if (!isRestarting(reason)) setRefused(after)
        throw reason
      }
    })
  }
  /** Goes on from an answer that a restart of phlo cut off. */
  const pickUp = ({ id }: Ask) => {
    setBefore(all)
    void answer(() =>
      askAssistant({
        data: { env, ask: { kind: 'chat', chat, after_restart: id } },
      }),
    )
  }
  usePickUp(asking, all, pickUp)
  const next = asking.busy ? undefined : done.at(0)
  const goesOn = React.useRef(goOn)
  goesOn.current = goOn
  React.useEffect(() => {
    if (!next) return
    setDone((now) => now.filter((one) => one !== next))
    void goesOn.current(next)
  }, [next])
  // Whoever asks or starts anew meanwhile no longer waits for it.
  const wanted = React.useRef<string | null>(null)
  const show = async (id: string) => {
    wanted.current = id
    const found = await getChat({ data: { env, id } })
    if (wanted.current !== id) return
    asking.stop()
    setApproveAll(found.items.at(-1)?.approve_all ?? false)
    setSent(null)
    setListing(false)
    setDone([])
    setRefused(null)
    setKept(null)
    const last = found.items.at(-1)
    if (last?.state !== 'working') {
      setBefore(found.items)
      return
    }
    // The page was loaded again before its answer was there.
    setBefore(found.items.slice(0, -1))
    void answer(() => Promise.resolve(last))
  }
  const { opening, error, letGo } = useChatKept(env, open, chat, show)
  const { full } = useAssistant()
  // A page has room for them beside the chat, and a small screen opens them instead of it.
  const beside = !useNarrow() && full
  React.useEffect(() => {
    if (beside) setListing(false)
  }, [beside])
  const answered = asking.busy ? null : all.length
  React.useEffect(() => {
    if (chat && answered !== null) void readAgain('chats', env)
  }, [chat, answered, env])
  const earlier = (
    <Earlier
      env={env}
      now={chat}
      onShow={show}
      onForgot={(id) => id === chat && start()}
    />
  )
  return (
    <>
      <Top onClose={onClose}>
        <Button
          variant="ghost"
          size="icon"
          aria-label="New chat"
          title="New chat"
          onClick={start}
        >
          <SquarePenIcon />
        </Button>
        {beside ? null : (
          <Button
            variant="ghost"
            size="icon"
            aria-label="Earlier chats"
            title="Earlier chats"
            aria-pressed={listing}
            onClick={() => setListing(!listing)}
          >
            <HistoryIcon />
          </Button>
        )}
      </Top>
      <div className="flex min-h-0 flex-1">
        {beside ? (
          <SideList name="chats" aria-label="Earlier chats" className="p-0">
            {earlier}
          </SideList>
        ) : null}
        <div className="flex min-w-0 flex-1 flex-col">
          {error ? (
            <Notice tone="warn" strip>
              The chat from before did not open: {error}
            </Notice>
          ) : null}
          {listing ? (
            earlier
          ) : opening ? (
            <Said className="flex-1 p-3">Opening the chat…</Said>
          ) : (
            <Talk
              env={env}
              all={all}
              sent={sent}
              asking={asking}
              kept={kept}
              refused={refused}
              onAsk={(words, about) => void ask(words, about)}
              onDone={(one) => setDone((now) => [...now, one])}
              onPickUp={pickUp}
            />
          )}
          <Composer
            open={open}
            text={text}
            busy={asking.busy}
            approveAll={approveAll}
            onApproveAll={setApproveAll}
            onWords={setText}
            onSend={(about) => void ask(text.trim(), about)}
            onStop={() => {
              // What it had said so far stays, as its server keeps it too.
              if (asked) setBefore([...before, { ...asked, state: 'stopped' }])
              asking.stop()
              setSent(null)
            }}
          />
        </div>
      </div>
    </>
  )
}

/** An offer that was done, by its question and its place there. */
type Done = { ask: string; number: number }

const minutes = 60_000
/** Whoever opens a chat of last week does not expect it to go on by itself. */
const isRecent = ({ finished_at: end, asked_at: asked }: Ask) =>
  Date.now() - Date.parse(end ?? asked) < 15 * minutes

/** It starts phlo again each time that it goes on. */
const loops = (all: Array<Ask>) =>
  all.length >= 4 && all.slice(-4).every(({ state }) => state === 'cut_off')

/** Goes on by itself from the last answer, when a restart of phlo cut it off just now. */
function usePickUp(
  { asked, busy, trouble }: Asking,
  all: Array<Ask>,
  pickUp: (cut: Ask) => void,
) {
  const last = busy || trouble ? undefined : all.at(-1)
  const picksUp = React.useRef(pickUp)
  picksUp.current = pickUp
  const pickedUp = React.useRef<string | null>(null)
  const goesOnFrom =
    last?.state === 'cut_off' &&
    (last === asked || isRecent(last)) &&
    !loops(all)
      ? last
      : null
  React.useEffect(() => {
    if (!goesOnFrom || pickedUp.current === goesOnFrom.id) return
    pickedUp.current = goesOnFrom.id
    picksUp.current(goesOnFrom)
  }, [goesOnFrom])
}

function Talk({
  env,
  all,
  sent,
  asking,
  kept,
  refused,
  onAsk,
  onDone,
  onPickUp,
}: {
  env: Env
  all: Array<Ask>
  sent: string | null
  asking: Asking
  kept: { id: string; why: Kept } | null
  refused: Done | null
  onAsk: (words: string, about: AskAbout) => void
  onDone: (done: Done) => void
  onPickUp: (cut: Ask) => void
}) {
  const zone = useTimeZone()
  const { full } = useAssistant()
  const { list, inside, follow } = useFollowEnd()
  const last = all.at(-1)
  React.useEffect(follow, [follow, sent])
  if (!all.length && !sent && !asking.trouble) return <Empty onAsk={onAsk} />
  return (
    <div ref={list} className="min-h-0 flex-1 overflow-y-auto">
      <div
        ref={inside}
        className={cn('flex flex-col gap-4 px-3 py-3', column(full))}
      >
        {all.length ? (
          <Marker>{dayAndClock(all[0].asked_at, zone)}</Marker>
        ) : null}
        {all.map((one) => (
          <Exchange
            key={one.id}
            env={env}
            ask={one}
            kept={one.id === kept?.id ? kept.why : null}
            refused={one.id === refused?.ask ? refused.number : null}
            away={one === asking.asked && asking.away}
            onDone={onDone}
            onPickUp={
              one === last && !asking.busy ? () => onPickUp(one) : undefined
            }
          />
        ))}
        {sent ? <Asked>{sent}</Asked> : null}
        {asking.away && !asking.asked ? <Restarting /> : null}
        {asking.trouble && last?.state !== 'failed' ? (
          <Notice tone="bad">{asking.trouble}</Notice>
        ) : null}
      </div>
    </div>
  )
}

function Asked({ children }: { children: string }) {
  return (
    <Message align="end">
      <MessageContent>
        <Bubble>{children}</Bubble>
      </MessageContent>
    </Message>
  )
}

const isDone = (offer: ChatParts['offers'][number]) =>
  offer.kind === 'request'
    ? offer.request !== null
    : offer.kind === 'web'
      ? offer.done
      : offer.change !== null || offer.job !== null

/** A question with its answer, or as much of the answer as there is. */
function Exchange({
  env,
  ask,
  kept,
  refused,
  away,
  onDone,
  onPickUp,
}: {
  env: Env
  ask: Ask
  kept: Kept | null
  /** The number of an offer that phlo would not go on from. */
  refused: number | null
  /** phlo starts again while it answers this. */
  away: boolean
  onDone: (done: Done) => void
  /** Goes on from it, when a restart cut it off and nothing came after it. */
  onPickUp?: () => void
}) {
  const parts = chatPartsSchema.safeParse(ask.result ?? {})
  const { steps, queries, offers, pages, sources, tables } = parts.success
    ? parts.data
    : chatPartsSchema.parse({})
  const working = ask.state === 'working'
  const linkOf = (code: string) => {
    const name = code.toLowerCase()
    const table = tables.find(
      (one) => one.name === name || one.name.split('.').at(-1) === name,
    )
    return table ? (
      <Link
        to="/assets/$assetId"
        params={{ assetId: table.asset_id }}
        search={{ env }}
        className="font-mono text-[12.5px] text-link hover:underline"
      >
        {code}
      </Link>
    ) : undefined
  }
  return (
    <>
      {ask.goes_on ? (
        <Marker>{ask.text?.replaceAll('`', '')}</Marker>
      ) : (
        <Asked>{ask.text ?? ''}</Asked>
      )}
      <Message>
        <MessageContent>
          {steps.length ? (
            <Fold
              title={`Looked up ${counted(steps.filter(({ kind }) => kind !== 'said').length, 'thing')}`}
              open={working}
              className="text-muted-foreground"
            >
              <ul className="m-0 ml-[5px] flex list-none flex-col gap-1.5 border-l border-line py-0.5 pl-3.5 text-[12.5px]">
                {steps.map(({ kind, text }, index) => {
                  const Icon = stepIcons[kind]
                  return (
                    <li key={index} className="flex items-start gap-2">
                      <Icon className="mt-[3px] size-3 shrink-0" aria-hidden />
                      <span className="min-w-0 [overflow-wrap:anywhere]">
                        {text}
                      </span>
                    </li>
                  )
                })}
              </ul>
            </Fold>
          ) : null}
          {ask.said ? (
            <Markdown
              source={markNames(
                ask.said,
                tables.map(({ name }) => name),
              )}
              growing={working}
              linkOf={linkOf}
              className="text-[13px] leading-normal text-foreground"
            />
          ) : null}
          {working ? null : <Sources sources={sources} />}
          {queries.map((query, index) => (
            <QueryBlock key={index} env={env} {...query} />
          ))}
          {/* Not before it is all there, because an answer can still change its offer. */}
          {working ? null : (
            <Offers
              env={env}
              ask={ask}
              offers={offers}
              refused={refused}
              onDone={onDone}
            />
          )}
          {working ? null : <PageButtons env={env} pages={pages} kept={kept} />}
          <HowItIs ask={ask} away={away} onPickUp={onPickUp} />
        </MessageContent>
      </Message>
    </>
  )
}

/** What an answer offers to do, each with its button. */
function Offers({
  env,
  ask,
  offers,
  refused,
  onDone,
}: {
  env: Env
  ask: Ask
  offers: ChatParts['offers']
  refused: number | null
  onDone: (done: Done) => void
}) {
  const cut = ask.state === 'cut_off'
  return offers.map((offer, number) =>
    // The next answer offers again what nobody could press yet.
    cut && !isDone(offer) ? null : (
      <OfferCard
        key={number}
        env={env}
        ask={ask.id}
        number={number}
        offer={offer}
        refused={number === refused}
        onOver={(request) => {
          // Whoever stopped it does not want it to go on by itself.
          if (ask.state === 'stopped') return
          // The answer after a restart waits for what this one did by itself.
          const alone = request?.ahead || request?.by_itself
          if (cut && (!request || alone)) return
          onDone({ ask: ask.id, number })
        }}
      />
    ),
  )
}

/** What an answer is doing, or how it ended when that was not with an answer. */
function HowItIs({
  ask,
  away,
  onPickUp,
}: {
  ask: Ask
  away: boolean
  onPickUp?: () => void
}) {
  if (ask.state === 'working')
    return away ? (
      <Restarting />
    ) : (
      <Said className="flex items-center gap-2">
        <span className="size-1.5 animate-pulse rounded-full bg-link" />
        {ask.doing ?? 'Thinking'}…
      </Said>
    )
  if (ask.state === 'stopped') return <Said>You stopped it.</Said>
  if (ask.state === 'failed') return <Notice tone="bad">{ask.why}</Notice>
  if (ask.state === 'cut_off' && onPickUp)
    return (
      <div className="flex flex-wrap items-center gap-2">
        <Said>phlo started again before this was finished.</Said>
        <Button size="sm" variant="outline" onClick={onPickUp}>
          Go on
        </Button>
      </div>
    )
  return null
}

/** The pages on the web that an answer is from, for whoever wants to check it. */
function Sources({ sources }: { sources: ChatParts['sources'] }) {
  if (!sources.length) return null
  return (
    <Fold
      title={`From ${counted(sources.length, 'page')} on the web`}
      open={sources.length <= 3}
      className="text-muted-foreground"
    >
      <ul className="m-0 flex list-none flex-col gap-1 p-0 text-[12.5px]">
        {sources.map(({ address, title }) => (
          <li key={address} className="min-w-0 [overflow-wrap:anywhere]">
            <a
              href={address}
              target="_blank"
              rel="noreferrer"
              title={address}
              className="text-link hover:underline"
            >
              {title}
            </a>{' '}
            {new URL(address).hostname}
          </li>
        ))}
      </ul>
    </Fold>
  )
}

function QueryBlock({
  env,
  sql,
  problem,
}: {
  env: Env
  sql: string
  problem: string | null
}) {
  return (
    <div className="shrink-0 overflow-hidden rounded-lg border border-border">
      <SqlText className="max-h-72 overflow-y-auto bg-sunken">{sql}</SqlText>
      {problem ? (
        <Notice tone="warn" strip className="border-b-0">
          The query engine does not take it yet: {problem}
        </Notice>
      ) : null}
      <div className="flex items-center gap-1.5 border-t border-line px-2 py-1.5">
        <IfPage name="query">
          <Link
            to="/query"
            search={{ env, sql }}
            className={buttonVariants({ size: 'sm' })}
          >
            Open in Query
          </Link>
        </IfPage>
        <CopyButton text={sql} />
      </div>
    </div>
  )
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = React.useState(false)
  return (
    <Button
      size="sm"
      variant="ghost"
      onClick={() =>
        void navigator.clipboard.writeText(text).then(
          () => {
            setCopied(true)
            window.setTimeout(() => setCopied(false), 2000)
          },
          // The browser can refuse. The text can still be selected.
          () => undefined,
        )
      }
    >
      {copied ? 'Copied' : 'Copy'}
    </Button>
  )
}

const ideas = {
  table: [
    'What is this table, and who uses it?',
    'What would break if a column here got another name?',
  ],
  run: ['Why did this run fail, and how do we put it right?'],
  problem: ['What would put this right?', 'What does it hold up?'],
  sql: ['What does this query count?'],
  any: [
    'What went wrong this week, and how do we put it right?',
    'Which tables should I start with?',
    'What metrics do we have?',
  ],
}

/** Before the first question: what it can do, and a few to start with. */
function Empty({ onAsk }: { onAsk: (words: string, about: AskAbout) => void }) {
  const { state, full } = useAssistant()
  const page = usePageAbout()
  const own = page
    ? page.about.problem
      ? ideas.problem
      : page.about.run
        ? ideas.run
        : page.about.table
          ? ideas.table
          : ideas.sql
    : []
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto py-3">
      <div
        className={cn(
          'flex flex-col gap-3 px-3 text-[13px]',
          full ? 'my-auto' : 'mt-auto',
          column(full),
        )}
      >
        <div>
          <Heading level={full ? 2 : 3}>Ask about your lakehouse</Heading>
          <p className="m-0 mt-1 text-muted-foreground">
            Flo looks up tables, metrics, runs
            {state?.shows_files ? ' and the project’s files' : ''} that you may
            see{state?.searches_web ? ', searches the web' : ''}, and offers to
            do things for you. You approve each one first, unless you choose
            otherwise below or your project lets agents do it.
            {state?.shows_rows ? '' : ' It does not see rows.'}
          </p>
        </div>
        <ul className="m-0 flex list-none flex-col gap-1.5 p-0">
          {[...own, ...ideas.any].slice(0, 4).map((one) => (
            <li key={one}>
              <Button
                variant="outline"
                className="h-auto w-full justify-start py-1.5 text-left whitespace-normal lg:h-auto"
                onClick={() => onAsk(one, page?.about ?? {})}
              >
                {one}
              </Button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

const approvals = [
  { value: 'each', label: 'Ask for every action' },
  { value: 'all', label: 'Approve all actions' },
] as const

function Composer({
  open,
  text,
  busy,
  approveAll,
  onApproveAll,
  onWords,
  onSend,
  onStop,
}: {
  open: boolean
  text: string
  busy: boolean
  approveAll: boolean
  onApproveAll: (all: boolean) => void
  onWords: (text: string) => void
  onSend: (about: AskAbout) => void
  onStop: () => void
}) {
  const { state, full } = useAssistant()
  const page = usePageAbout()
  const pages = useOpenPaths()
    .filter((href) => !href.startsWith('/ask'))
    .map(asShown)
  const [left, setLeft] = React.useState<string | null>(null)
  const taken = page && left !== page.name ? page : null
  const field = React.useRef<HTMLTextAreaElement>(null)
  const was = React.useRef<{ full: boolean } | null>(null)
  React.useEffect(() => {
    // Whoever goes on from its page to another one is busy there, and so is whoever loads a
    // page again with the chat beside it.
    const goesOn = !full && (was.current ? was.current.full : open)
    was.current = { full }
    if (open && !goesOn) field.current?.focus()
  }, [open, full])
  const send = () => {
    if (busy || !text.trim()) return
    // Whoever takes the page away does not want it to be known.
    onSend(page && !taken ? {} : { ...taken?.about, open: pages })
  }
  return (
    <form
      className={cn('shrink-0 px-3 pb-2.5', column(full))}
      onSubmit={(event) => {
        event.preventDefault()
        send()
      }}
    >
      <div className="rounded-xl border border-input bg-card focus-within:border-primary">
        <Textarea
          ref={field}
          aria-label="Ask Flo"
          rows={2}
          maxLength={8000}
          placeholder={
            taken ? `Ask about ${taken.name}, or anything else` : 'Ask anything'
          }
          className="field-sizing-content block max-h-40 min-h-[52px] border-0 bg-transparent pt-2.5 pb-1 text-[16px] placeholder:text-muted-foreground focus-visible:ring-0 lg:text-[13px]"
          value={text}
          onChange={(event) => onWords(event.target.value)}
          onKeyDown={(event) => {
            if (
              event.key !== 'Enter' ||
              event.shiftKey ||
              event.nativeEvent.isComposing
            )
              return
            event.preventDefault()
            send()
          }}
        />
        <div className="flex items-center gap-1.5 px-2 pb-2">
          {taken ? (
            <span className="inline-flex h-6 min-w-0 items-center gap-1.5 rounded-md bg-soft pr-1 pl-2 text-[12.5px] text-text-2">
              {taken.name === 'your query' ? (
                <CodeIcon className="size-3 shrink-0" aria-hidden />
              ) : taken.name === 'this run' ? (
                <WorkflowIcon className="size-3 shrink-0" aria-hidden />
              ) : (
                <DatabaseIcon className="size-3 shrink-0" aria-hidden />
              )}
              <span className="truncate">{taken.name}</span>
              <Button
                type="button"
                size="icon-xs"
                variant="ghost"
                aria-label={`Leave out ${taken.name}`}
                className="size-4 rounded lg:size-4"
                onClick={() => setLeft(taken.name)}
              >
                <XIcon className="size-3" />
              </Button>
            </span>
          ) : null}
          <Select
            size="sm"
            aria-label="Before it does something"
            // It counts from the next question, so it cannot change during an answer.
            disabled={busy}
            value={approveAll ? 'all' : 'each'}
            options={approvals}
            onValueChange={(value) => onApproveAll(value === 'all')}
            className={cn(
              'w-auto shrink-0 border-transparent bg-transparent px-1.5 text-muted-foreground hover:bg-soft lg:px-1.5',
              approveAll && 'bg-warn-soft text-warn-ink hover:bg-warn-soft',
            )}
          />
          {busy ? (
            <Button
              type="button"
              size="icon-sm"
              variant="secondary"
              className="ml-auto rounded-full"
              aria-label="Stop"
              onClick={onStop}
            >
              <SquareIcon className="fill-current" />
            </Button>
          ) : (
            // Its own key: a click that stops must not become one that sends.
            <Button
              key="send"
              type="submit"
              size="icon-sm"
              className="ml-auto rounded-full"
              aria-label="Send"
              disabled={!text.trim()}
            >
              <ArrowUpIcon />
            </Button>
          )}
        </div>
      </div>
      <p className="m-0 px-1 pt-1.5 text-xs text-muted-foreground">
        {approveAll
          ? 'In this chat it does everything at once, except what takes your signature, password or review. A web page or file that it reads could mislead it. '
          : null}
        {state?.chat?.model
          ? `Answers come from ${state.chat.model} at ${state.chat.where}. `
          : null}
        Check what matters.
      </p>
    </form>
  )
}

/** The chats that someone had before. Only they see them. */
function Earlier({
  env,
  now,
  onShow,
  onForgot,
}: {
  env: Env
  now: string | undefined
  onShow: (id: string) => Promise<void>
  onForgot: (id: string) => void
}) {
  const zone = useTimeZone()
  const [gone, setGone] = React.useState<Array<string>>([])
  const [error, setError] = React.useState<string | null>(null)
  // Read again each time the list opens, since a chat may have been added.
  const [opened] = React.useState(() => Date.now())
  const read = useRead(['chats', env, opened], () =>
    getChats({ data: { env } }),
  )
  const chats = (read.value?.items ?? []).filter(({ id }) => !gone.includes(id))
  const attempt = (work: Promise<unknown>) =>
    work.catch((reason: unknown) => setError(errorWords(reason)))
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-1 overflow-y-auto p-2">
      <Said tone="bad" className="px-1">
        {error ?? read.error}
      </Said>
      {read.value && !chats.length ? (
        <Said className="px-1">You have no earlier chats.</Said>
      ) : null}
      <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
        {chats.map((chat) => (
          <li key={chat.id} className="flex items-center gap-1">
            <Button
              variant="item"
              aria-current={chat.id === now ? 'true' : undefined}
              className="min-w-0 flex-1"
              onClick={() => void attempt(onShow(chat.id))}
            >
              <span className="min-w-0 flex-1 truncate">{chat.title}</span>
              <span className="shrink-0 text-[12px] text-muted-foreground">
                {moment(chat.last_at, zone, Date.now())}
              </span>
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              aria-label={`Delete the chat “${chat.title}”`}
              title="Delete"
              onClick={() =>
                void attempt(
                  deleteChat({ data: { env, id: chat.id } }).then(() => {
                    setGone((all) => [...all, chat.id])
                    onForgot(chat.id)
                  }),
                )
              }
            >
              <Trash2Icon />
            </Button>
          </li>
        ))}
      </ul>
    </div>
  )
}

const inMenu =
  'aria-pressed:bg-primary-soft aria-pressed:text-primary-ink aria-[current=page]:bg-primary-soft aria-[current=page]:text-primary-ink'

/** Opens the chat from the menu, beside the page or as a page. It shows once Flo is on. */
export function AskButton({ env }: { env: Env }) {
  const { shows, open, setOpen, full, leave } = useAssistant()
  return shows ? (
    <div
      role="group"
      aria-label="Flo"
      className={cn(
        'flex rounded-lg border border-border bg-raised',
        (open || full) && 'border-primary-line',
      )}
    >
      <Button
        variant="ghost"
        size="lg"
        aria-pressed={open && !full}
        title="Ask Flo beside the page (⌘ / Ctrl J)"
        onClick={() => (full ? leave(true) : setOpen(!open))}
        className={cn(
          'h-[34px] min-w-0 flex-1 justify-start gap-2.5 rounded-r-none rounded-l-[7px] px-2.5 text-text-2',
          inMenu,
        )}
      >
        <SparklesIcon className="size-4 text-link" />
        <span>Ask Flo</span>
        <Kbd className="ml-auto">⌘J</Kbd>
      </Button>
      <Link
        to="/ask"
        search={{ env }}
        aria-label="Flo as a whole page"
        title="Flo as a whole page (G, then A)"
        aria-current={full ? 'page' : undefined}
        className={buttonVariants({
          variant: 'ghost',
          size: 'icon',
          className: cn(
            'h-[34px] w-9 rounded-l-none rounded-r-[7px] border-l border-border lg:h-[34px] lg:w-9',
            inMenu,
          ),
        })}
      >
        <Maximize2Icon />
      </Link>
    </div>
  ) : null
}

/** Opens the chat on a phone, where the menu is at the bottom. */
export function AskIconButton() {
  const { shows, setOpen } = useAssistant()
  return shows ? (
    <Button
      variant="ghost"
      size="icon"
      aria-label="Ask Flo"
      className="size-11"
      onClick={() => setOpen(true)}
    >
      <SparklesIcon className="size-[18px] text-link" />
    </Button>
  ) : null
}
