/** What the chat offers to do: exactly what would happen, a button, and how it went. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import {
  GlobeIcon,
  LetterTextIcon,
  WorkflowIcon,
  WrenchIcon,
} from 'lucide-react'
import {
  chatPartsSchema,
  dismissOffer,
  doOffer,
} from '@/lib/data/api/assistant'
import { isOver } from '@/lib/data/api/host'
import { diffLines, hunks } from '@/lib/line-diff'
import { requestTone, stateWords, waits } from '@/lib/requests'
import { useFollowedJob } from '@/lib/use-followed-job'
import { useFollowedRequest } from '@/lib/use-followed-request'
import { cn } from '@/lib/utils'
import { counted, errorWords, listed } from '@/lib/words'
import {
  DraftedWords,
  draftCount,
  useOwnWords,
} from '@/components/ask/drafted-words'
import { Tried } from '@/components/ask/tried'
import { HostProgress } from '@/components/host/change-dialog'
import { ActionButton } from '@/components/phlo/action-button'
import { RequestActs } from '@/components/requests/request-pane'
import { EndsBadge, Step, StepBody } from '@/components/requests/step'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { useReadAgain } from '@/lib/panes/context'
import { readJobNamesAgain } from '@/components/jobs/job-name'
import type { LucideIcon } from 'lucide-react'
import type { Ask, Offer } from '@/lib/data/api/assistant'
import type { HostJob } from '@/lib/data/api/host'
import type { AgentRequest } from '@/lib/data/api/requests'
import type { DiffLine } from '@/lib/line-diff'
import type { Env } from '@/lib/data/types'

type Requested = Extract<Offer, { kind: 'request' }>
type OnTheWeb = Extract<Offer, { kind: 'web' }>
/** What becomes a change of the project, with a button of its own. */
type Written = Exclude<Offer, Requested | OnTheWeb>

const icons = { models: WorkflowIcon, descriptions: LetterTextIcon }
const words = {
  models: {
    do: 'Put it live',
    doing: 'Putting it live and building the tables',
    done: 'It is live, and the tables are built.',
  },
  descriptions: {
    do: 'Save',
    doing: 'Saving them',
    done: 'Saved in the project’s files.',
  },
}

function titleOf(offer: Written) {
  if (offer.kind === 'models')
    return `Change ${listed(offer.files.map(({ path }) => path.split('/').at(-1) ?? path))}`
  const columns = offer.tables.reduce(
    (sum, table) => sum + table.columns.length,
    0,
  )
  const tables =
    offer.tables.length === 1
      ? offer.tables[0].table
      : counted(offer.tables.length, 'table')
  return `Describe ${tables}${columns ? `, ${counted(columns, 'column')}` : ''}`
}

type CardProps<T> = {
  env: Env
  ask: string
  number: number
  offer: T
  /** The chat could not go on from it. */
  refused: boolean
  /** It can be tried here first, and go live from here after that. */
  tries?: boolean
  /** It was seen to end, so that the chat can go on from there. */
  onOver: (request?: AgentRequest) => void
}

export function OfferCard({ offer, ...more }: CardProps<Offer>) {
  switch (offer.kind) {
    case 'request':
      return offer.request ? (
        <RequestCard id={offer.request} offer={offer} {...more} />
      ) : null
    case 'web':
      return <WebCard offer={offer} {...more} />
    default:
      return <WrittenCard offer={offer} {...more} />
  }
}

function Card({
  icon: Icon,
  title,
  why,
  children,
}: {
  icon: LucideIcon
  title: string
  why: string
  children: React.ReactNode
}) {
  return (
    <section
      aria-label={title}
      className="shrink-0 overflow-hidden rounded-lg border border-border"
    >
      <div className="flex flex-col gap-0.5 px-3 py-2">
        <div className="flex items-start gap-2 font-medium">
          <Icon className="mt-[3px] size-3.5 shrink-0 text-link" aria-hidden />
          <span className="min-w-0 [overflow-wrap:anywhere]">{title}</span>
        </div>
        {why ? <p className="m-0 text-muted-foreground">{why}</p> : null}
      </div>
      {children}
    </section>
  )
}

/** A question for the web, all of it, because it leaves the lakehouse. */
function WebCard({
  env,
  ask,
  number,
  offer,
  refused,
  onOver,
}: CardProps<OnTheWeb>) {
  const [state, setState] = React.useState(
    offer.done ? 'done' : offer.dismissed ? 'dismissed' : 'waits',
  )
  const [error, setError] = React.useState<string | null>(null)
  return (
    <Card
      icon={GlobeIcon}
      title="Look this up on the web"
      why="The chat has seen data. Check that none of it is in this question, because the question goes to the search engine of your model’s provider."
    >
      <p className="m-0 border-t border-line bg-sunken px-3 py-2 whitespace-pre-wrap [overflow-wrap:anywhere]">
        {offer.question}
      </p>
      <div className="flex flex-wrap items-center gap-1.5 border-t border-line px-3 py-2">
        {state === 'waits' || (state === 'done' && refused) ? (
          <>
            <ActionButton
              size="sm"
              operation="v1_assistant_ask"
              onClick={() => {
                setState('done')
                onOver()
              }}
            >
              Look it up
            </ActionButton>
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                setError(null)
                dismissOffer({ data: { env, id: ask, number } }).then(
                  () => setState('dismissed'),
                  (reason: unknown) => setError(errorWords(reason)),
                )
              }}
            >
              Dismiss
            </Button>
          </>
        ) : (
          <Said>
            {state === 'done' ? 'You approved it.' : 'You dismissed it.'}
          </Said>
        )}
        {error ? <Said tone="bad">{error}</Said> : null}
      </div>
    </Card>
  )
}

/** phlo starts again, often because of what was just approved. */
export const Restarting = ({ className }: { className?: string }) => (
  <Said className={cn('flex items-center gap-2', className)}>
    <span className="size-1.5 shrink-0 animate-pulse rounded-full bg-warn" />
    phlo is starting again. This goes on by itself once it is back.
  </Said>
)

/** A no without a reason ends it. With one, the chat can offer something better. */
const saysMore = ({ state, reason }: AgentRequest) =>
  state === 'rejected' ? reason !== null : state !== 'expired'

/** The same request that waits under Agent requests, so either place can decide it. */
function RequestCard({
  env,
  id: asked,
  offer,
  onOver,
}: CardProps<Requested> & { id: string }) {
  const readAgain = useReadAgain()
  // The pages beside the chat show what it changed.
  const showIt = React.useCallback(() => {
    void readAgain()
    void readJobNamesAgain()
  }, [readAgain])
  const { request, error, away, lookAgain } = useFollowedRequest(
    env,
    asked,
    (now) => {
      showIt()
      if (saysMore(now)) onOver(now)
    },
  )
  const [undoing, setUndoing] = React.useState<string | null>(null)
  const undo = useFollowedRequest(env, undoing, lookAgain)
  // It can be over before anything here saw it at work.
  const undone = undo.request?.state === 'done'
  React.useEffect(() => {
    if (undone) showIt()
  }, [undone, showIt])
  return (
    <Card icon={WrenchIcon} title={offer.title} why={offer.why}>
      <div className="border-t border-line [&>section:last-child]:border-b-0">
        {request ? <Steps env={env} request={request} /> : null}
        {request && !waits(request) ? (
          <How request={undo.request ?? request} />
        ) : null}
        {request ? (
          <RequestActs
            env={env}
            request={request}
            onDecided={lookAgain}
            onUndone={({ id }) => {
              setUndoing(id)
              lookAgain()
            }}
          />
        ) : null}
        {away ? <Restarting className="px-3 py-2" /> : null}
        {error || undo.error || (!request && !away) ? (
          <Said className="px-3 py-2" tone={error ? 'bad' : 'quiet'}>
            {error ?? undo.error ?? 'Looking at it…'}
          </Said>
        ) : null}
      </div>
    </Card>
  )
}

/** What it does. A single step has the title of the card. */
function Steps({ env, request }: { env: Env; request: AgentRequest }) {
  const { steps, shown_once: once } = request
  return steps.length === 1 ? (
    <div className="flex flex-col items-start gap-2 border-b border-line px-3 py-2 last:border-b-0 *:max-w-full [&>:last-child]:w-full">
      <EndsBadge step={steps[0]} />
      <StepBody env={env} step={steps[0]} once={once['1']} />
    </div>
  ) : (
    steps.map((step) => (
      <Step
        key={step.number}
        env={env}
        step={step}
        alone={false}
        once={once[String(step.number)]}
      />
    ))
  )
}

function How({ request }: { request: AgentRequest }) {
  const said = request.undoes
    ? request.steps.find(({ state }) => state === 'failed')?.said
    : request.reason
  return (
    <div className="flex flex-col gap-1 border-b border-line px-3 py-2 last:border-b-0">
      <span className="flex items-center gap-2">
        <StateMark tone={requestTone(request.state)} />
        {request.undoes ? `${request.title}. ` : null}
        {stateWords(request)}.
      </span>
      {said ? <Said>{said}</Said> : null}
    </div>
  )
}

const offerAt = (ask: Ask, number: number) =>
  chatPartsSchema.parse(ask.result ?? {}).offers.at(number)

function WrittenCard({
  env,
  ask,
  number,
  offer: first,
  tries = false,
  onOver,
}: CardProps<Written>) {
  const readAgain = useReadAgain()
  const [offer, setOffer] = React.useState(first)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  // A quick one can be over before anything here saw it at work.
  const started = React.useRef(false)
  const goOn = () => {
    started.current = false
    void readAgain()
    onOver()
  }
  const { job, away } = useFollowedJob(
    env,
    offer.job,
    (seenAtWork) => {
      if (started.current || seenAtWork) goOn()
    },
    offer.change,
  )
  const act = async (work: () => Promise<Ask>) => {
    setBusy(true)
    setError(null)
    try {
      const now = offerAt(await work(), number)
      if (!now || now.kind === 'request' || now.kind === 'web') return
      setOffer(now)
      // Kept as a change and not put live, so there is no job to wait for.
      if (now.change && !now.job) goOn()
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  const at = { env, id: ask, number }
  const own = useOwnWords()
  const drafts = offer.kind === 'descriptions' ? offer.tables : []
  const say = words[offer.kind]
  return (
    <Card icon={icons[offer.kind]} title={titleOf(offer)} why={offer.why}>
      {offer.kind === 'models'
        ? offer.files.map((file) => <Lines key={file.path} {...file} />)
        : null}
      {offer.kind === 'descriptions' ? (
        <DraftedWords
          tables={offer.tables}
          own={own}
          open={!offer.change && !offer.dismissed && !busy}
        />
      ) : null}
      <div className="flex flex-col gap-1.5 border-t border-line px-3 py-2">
        {offer.job ? (
          <HostProgress
            job={job}
            away={away}
            doing={say.doing}
            done={say.done}
          />
        ) : offer.change && tries ? (
          <Tried
            env={env}
            change={offer.change}
            busy={busy}
            onLive={() => {
              started.current = true
              void act(() =>
                doOffer({ data: { ...at, keep: false, words: [] } }),
              )
            }}
          />
        ) : offer.change ? (
          <Said>It is kept as a change, and is not live yet.</Said>
        ) : offer.dismissed ? (
          <Said>You dismissed it.</Said>
        ) : null}
        <Buttons
          env={env}
          offer={offer}
          job={job}
          busy={busy}
          tries={tries}
          drafts={draftCount(drafts, own)}
          onDo={(keep) => {
            started.current = true
            void act(() => doOffer({ data: { ...at, keep, words: own.words } }))
          }}
          onDismiss={() => void act(() => dismissOffer({ data: at }))}
        />
        {error ? <Said tone="bad">{error}</Said> : null}
      </div>
    </Card>
  )
}

function DoButtons({
  kind,
  again,
  busy,
  tries,
  drafts,
  onDo,
}: {
  kind: Written['kind']
  again: boolean
  busy: boolean
  tries: boolean
  drafts: number
  onDo: (keep: boolean) => void
}) {
  return (
    <>
      <ActionButton
        size="sm"
        operation="v1_assistant_offer_do"
        disabled={busy || (kind === 'descriptions' && !drafts)}
        onClick={() => onDo(false)}
      >
        {again
          ? 'Try again'
          : kind === 'descriptions'
            ? `Save ${counted(drafts, 'description')}`
            : words[kind].do}
      </ActionButton>
      {kind === 'models' && !again ? (
        <Button
          size="sm"
          variant="outline"
          disabled={busy}
          onClick={() => onDo(true)}
        >
          {tries ? 'Try it first' : 'Keep it to try first'}
        </Button>
      ) : null}
    </>
  )
}

const didNotWork = (job: HostJob | null) =>
  job !== null && isOver(job) && job.state !== 'done'

/** What someone can still do with it. */
function Buttons({
  env,
  offer,
  job,
  busy,
  tries,
  drafts,
  onDo,
  onDismiss,
}: {
  env: Env
  offer: Written
  job: HostJob | null
  busy: boolean
  tries: boolean
  /** How many descriptions there are to save. */
  drafts: number
  onDo: (keep: boolean) => void
  onDismiss: () => void
}) {
  const isNew = !offer.job && !offer.change && !offer.dismissed
  // A change to models that did not go live waits on its own page.
  const again = !offer.change && didNotWork(job)
  if (!isNew && !again && !offer.change) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {isNew || again ? (
        <DoButtons
          kind={offer.kind}
          again={again}
          busy={busy}
          tries={tries}
          drafts={drafts}
          onDo={onDo}
        />
      ) : null}
      {offer.change ? (
        <Link
          to="/changes/$changeId"
          params={{ changeId: offer.change }}
          search={{ env }}
          className="text-link underline-offset-4 hover:underline"
        >
          Open the change
        </Link>
      ) : null}
      {isNew ? (
        <Button size="sm" variant="ghost" disabled={busy} onClick={onDismiss}>
          Dismiss
        </Button>
      ) : null}
    </div>
  )
}

const looks: Record<DiffLine['kind'], string> = {
  same: 'border-transparent text-text-2',
  added: 'border-ok-bar bg-ok-soft text-ok-ink',
  removed: 'border-bad bg-bad-soft text-bad-ink',
}
const marks = { same: '', added: 'New: ', removed: 'Gone: ' }

/** What changes in one file, all of it in sight: this is what someone says yes to. */
function Lines({
  path,
  before,
  content,
  added,
  removed,
}: {
  path: string
  before: string | null
  content: string
  added: number
  removed: number
}) {
  const lines = diffLines(before ?? '', content)
  const parts = before === null ? [lines] : hunks(lines)
  return (
    <Fold
      open
      className="border-t border-line"
      title={
        <span className="flex gap-2 font-mono text-[12px]">
          <span className="min-w-0 flex-1">{path}</span>
          <span className="shrink-0 pr-3">
            {added ? <span className="text-ok-ink">+{added}</span> : null}{' '}
            {removed ? <span className="text-bad-ink">−{removed}</span> : null}
          </span>
        </span>
      }
    >
      <div className="border-t border-line">
        <ChangedLines path={path} parts={parts} />
      </div>
    </Fold>
  )
}

/** The lines that go and come, with a few around them. */
export const ChangedLines = ({
  path,
  parts,
}: {
  path: string
  parts: Array<Array<DiffLine>>
}) => (
  <div className="bg-sunken py-1">
    {parts.map((part, index) => (
      <ol
        key={index}
        aria-label={`Lines of ${path}`}
        className={cn(
          'm-0 list-none p-0 font-mono text-[12px] leading-5',
          index > 0 && 'mt-1 border-t border-line pt-1',
        )}
      >
        {part.map((line, at) => (
          <li
            key={at}
            className={cn('border-l-2 pr-3 pl-2.5', looks[line.kind])}
          >
            <span className="sr-only">{marks[line.kind]}</span>
            <span className="whitespace-pre-wrap [overflow-wrap:anywhere]">
              {line.text || ' '}
            </span>
          </li>
        ))}
      </ol>
    ))}
  </div>
)
