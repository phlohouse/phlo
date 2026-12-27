/** What the chat offers to do: exactly what would happen, a button, and how it went. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import {
  DatabaseIcon,
  FilePenLineIcon,
  LetterTextIcon,
  SquareTerminalIcon,
  WorkflowIcon,
} from 'lucide-react'
import { chatPartsSchema, doOffer, undoOffer } from '@/lib/data/api/assistant'
import { isOver } from '@/lib/data/api/host'
import { diffLines, hunks } from '@/lib/line-diff'
import { useFollowedJob } from '@/lib/use-followed-job'
import { cn } from '@/lib/utils'
import { counted, errorWords, listed } from '@/lib/words'
import {
  DraftedWords,
  draftCount,
  useOwnWords,
} from '@/components/ask/drafted-words'
import { HostProgress } from '@/components/host/change-dialog'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { Said } from '@/components/ui/notice'
import type { Ask, Offer } from '@/lib/data/api/assistant'
import type { HostJob } from '@/lib/data/api/host'
import type { DiffLine } from '@/lib/line-diff'
import type { Env } from '@/lib/data/types'

const icons = {
  command: SquareTerminalIcon,
  load: DatabaseIcon,
  file: FilePenLineIcon,
  models: WorkflowIcon,
  descriptions: LetterTextIcon,
}
const words = {
  command: { do: 'Run it', doing: 'Running it', done: 'It ran.' },
  load: { do: 'Load', doing: 'Loading', done: 'Loaded.' },
  file: {
    do: 'Make this change',
    doing: 'Changing it, and checking that the project still loads',
    done: 'Changed. The project loads with it.',
  },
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

function titleOf(offer: Offer) {
  switch (offer.kind) {
    case 'command':
      return 'Run a command'
    case 'load': {
      const days = !offer.first_day
        ? ''
        : offer.first_day === offer.last_day
          ? ` for ${offer.first_day}`
          : `, ${offer.first_day} to ${offer.last_day}`
      const names = listed(offer.tables)
      return `Load ${names}${offer.onwards ? ` and what is built from ${offer.tables.length > 1 ? 'them' : 'it'}` : ''}${days}`
    }
    case 'descriptions': {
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
    default:
      return offer.files.length === 1 && offer.files[0].before === null
        ? 'Add a file'
        : `Change ${listed(offer.files.map(({ path }) => path.split('/').at(-1) ?? path))}`
  }
}

const offerAt = (ask: Ask, number: number) =>
  chatPartsSchema.parse(ask.result ?? {}).offers.at(number)

export function OfferCard({
  env,
  ask,
  number,
  offer: first,
  onOver,
}: {
  env: Env
  ask: string
  number: number
  offer: Offer
  /** It was seen to end, so that the chat can go on from there. */
  onOver: () => void
}) {
  const router = useRouter()
  const [offer, setOffer] = React.useState(first)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  // A quick one can be over before anything here saw it at work.
  const started = React.useRef(false)
  const goOn = () => {
    started.current = false
    void router.invalidate()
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
  const undone = useFollowedJob(env, offer.undo_job)
  const act = async (work: () => Promise<Ask>) => {
    setBusy(true)
    setError(null)
    try {
      const now = offerAt(await work(), number)
      if (!now) return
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
  const Icon = icons[offer.kind]
  const say = words[offer.kind]
  return (
    <section
      aria-label={titleOf(offer)}
      className="shrink-0 overflow-hidden rounded-lg border border-border"
    >
      <div className="flex flex-col gap-0.5 px-3 py-2">
        <div className="flex items-start gap-2 font-medium">
          <Icon className="mt-[3px] size-3.5 shrink-0 text-link" aria-hidden />
          <span className="min-w-0 [overflow-wrap:anywhere]">
            {titleOf(offer)}
          </span>
        </div>
        {offer.why ? (
          <p className="m-0 text-muted-foreground">{offer.why}</p>
        ) : null}
      </div>
      {offer.kind === 'command' ? (
        <pre className="m-0 border-t border-line bg-sunken px-3 py-2 font-mono text-[12px] leading-normal whitespace-pre-wrap [overflow-wrap:anywhere]">
          {offer.command}
        </pre>
      ) : null}
      {offer.kind === 'file' || offer.kind === 'models'
        ? offer.files.map((file) => <Lines key={file.path} {...file} />)
        : null}
      {offer.kind === 'descriptions' ? (
        <DraftedWords
          tables={offer.tables}
          own={own}
          open={!offer.change && !busy}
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
        ) : offer.change ? (
          <Said>It is kept as a change, and is not live yet.</Said>
        ) : null}
        {offer.undo_job ? (
          <HostProgress
            job={undone.job}
            away={undone.away}
            doing="Writing back what it said before"
            done="Undone. The file is as it was."
          />
        ) : null}
        <Buttons
          env={env}
          offer={offer}
          job={job}
          busy={busy}
          drafts={draftCount(drafts, own)}
          onDo={(keep) => {
            started.current = true
            void act(() => doOffer({ data: { ...at, keep, words: own.words } }))
          }}
          onUndo={() => void act(() => undoOffer({ data: at }))}
        />
        {error ? <Said tone="bad">{error}</Said> : null}
      </div>
    </section>
  )
}

function DoButtons({
  kind,
  again,
  busy,
  drafts,
  onDo,
}: {
  kind: Offer['kind']
  again: boolean
  busy: boolean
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
          Keep it to try first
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
  drafts,
  onDo,
  onUndo,
}: {
  env: Env
  offer: Offer
  job: HostJob | null
  busy: boolean
  /** How many descriptions there are to save. */
  drafts: number
  onDo: (keep: boolean) => void
  onUndo: () => void
}) {
  const isNew = !offer.job && !offer.change
  // A change to models that did not go live waits on its own page.
  const again = !offer.change && didNotWork(job)
  const canUndo =
    offer.kind === 'file' && job?.state === 'done' && !offer.undo_job
  if (!isNew && !again && !canUndo && !offer.change) return null
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {isNew || again ? (
        <DoButtons
          kind={offer.kind}
          again={again}
          busy={busy}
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
      {canUndo ? (
        <Button size="sm" variant="outline" disabled={busy} onClick={onUndo}>
          Undo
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
      <div className="border-t border-line bg-sunken py-1">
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
    </Fold>
  )
}
