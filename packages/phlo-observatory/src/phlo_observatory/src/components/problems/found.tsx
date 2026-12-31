/** What Flo found out about a problem, what that rests on, and what it offers to do. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { SparklesIcon } from 'lucide-react'
import { chatPartsSchema, getAsk } from '@/lib/data/api/assistant'
import {
  foundSchema,
  getChangesBefore,
  getChangesOf,
} from '@/lib/data/api/problems'
import { moment, useTimeZone } from '@/lib/time'
import { useAsk } from '@/lib/use-ask'
import { useRead } from '@/lib/use-read'
import { useAssistant } from '@/components/ask/assistant'
import { ChangedLines, OfferCard } from '@/components/ask/offers'
import { problemPlace } from '@/components/problems/line'
import { nameInside } from '@/components/problems/people'
import {
  problemKey,
  readProblemsAgain,
} from '@/components/problems/use-problem'
import { useActionPermission } from '@/components/phlo/action-availability'
import { IfPage } from '@/components/phlo/if-page'
import { Dot } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import { Block, Line, Lines } from '@/components/ui/split'
import { partsOfPatch } from '@/lib/line-diff'
import { flo } from '@/lib/upkeep'
import type { Changing } from '@/components/problems/use-problem'
import type {
  Evidence,
  Found,
  ProblemDetail,
  Source,
} from '@/lib/data/api/problems'
import type { Asking } from '@/lib/use-ask'
import type { Env } from '@/lib/data/types'

/** The mark of what Flo wrote. */
export const FromAsk = ({ children }: { children: React.ReactNode }) => (
  <span className="flex items-center gap-1.5">
    <SparklesIcon className="size-3.5 text-link" aria-hidden /> {children}
  </span>
)

/** While it works, with the way to stop it. */
export const Working = ({ asking }: { asking: Asking }) => (
  <div className="flex items-center gap-3">
    <Said as="span">{asking.doing}…</Said>
    <Button type="button" variant="link" onClick={() => void asking.stop()}>
      Stop
    </Button>
  </div>
)

type Props = {
  env: Env
  problem: ProblemDetail
  now: string
  changing: Changing
}

/** What is known, and the way to have it look (again). */
function useLooking(env: Env, { id, finding }: ProblemDetail) {
  // What it finds is kept with the problem, so it goes on when someone leaves the page.
  const asking = useAsk(env, { goesOn: true })
  const { asked } = asking
  // It shows also when it could not be kept.
  const own = foundSchema.safeParse(asked?.result?.finding).data
  const found: Found | undefined = finding ?? own
  return {
    asking,
    found,
    ask: finding ? finding.ask : (asked?.id ?? null),
    look: async (text?: string) => {
      const done = await asking.ask({ kind: 'look_into', problem_id: id, text })
      if (done) await readProblemsAgain()
    },
  }
}

export function FoundOut({ env, problem, now, changing }: Props) {
  const { ready } = useAssistant()
  const { asking, found, ask, look } = useLooking(env, problem)
  const { busy, trouble } = asking
  const { finding } = problem
  const mayLook = ready && !problem.ended_at
  if (!found && !busy && !trouble && !mayLook) return null
  const start = found || busy ? null : <Before onLook={() => void look()} />
  return (
    <Block
      title={
        found ? <WhoFound finding={finding} /> : <FromAsk>Ask Flo</FromAsk>
      }
      aside={finding ? <When finding={finding} now={now} /> : null}
    >
      <div className="flex flex-col gap-2.5 leading-normal">
        {found ? (
          <WhatItFound
            // Another answer starts with an empty field.
            key={finding?.at}
            env={env}
            problem={problem}
            found={found}
            ask={ask}
            busy={busy}
            changing={changing}
            onLook={mayLook ? look : undefined}
          />
        ) : null}
        {start}
        {busy ? <Working asking={asking} /> : null}
        {trouble ? <Notice tone="bad">{trouble}</Notice> : null}
      </div>
    </Block>
  )
}

const WhoFound = ({ finding }: Pick<ProblemDetail, 'finding'>) =>
  finding && !finding.from_assistant ? (
    'What was found'
  ) : (
    <FromAsk>What Flo found</FromAsk>
  )

function When({
  finding: { at, by, from_assistant: fromAssistant },
  now,
}: {
  finding: NonNullable<ProblemDetail['finding']>
  now: string
}) {
  const zone = useTimeZone()
  const who = fromAssistant
    ? by.you || by.id === flo
      ? ''
      : `, for ${nameInside(by)}`
    : `, ${nameInside(by)}`
  return `${moment(at, zone, now)}${who}`
}

const Before = ({ onLook }: { onLook: () => void }) => (
  <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
    <Button variant="outline" onClick={onLook}>
      <SparklesIcon /> Look into it
    </Button>
    <Said as="span">
      It reads the logs, the code, recent changes and earlier problems. It
      changes nothing.
    </Said>
  </div>
)

/** The words of a note that keeps it for whoever looks next. */
const noteOf = ({ headline, why, evidence, needs }: Found) =>
  [
    [headline, why].filter(Boolean).join(' '),
    ...evidence.map(({ says }) => `- ${says}`),
    needs && `Still needed: ${needs}`,
  ]
    .filter(Boolean)
    .join('\n')

function WhatItFound({
  env,
  problem,
  found,
  ask,
  busy,
  changing,
  onLook,
}: {
  env: Env
  problem: ProblemDetail
  found: Found
  /** The question that it answers, when this person asked it. */
  ask: string | null
  busy: boolean
  changing: Changing
  onLook?: (text?: string) => Promise<void>
}) {
  const { shows, state, openChat } = useAssistant()
  const mayWrite = useActionPermission('v1_problem_note').allowed
  const note = noteOf(found)
  const kept = problem.all_notes.some(({ text }) => text === note)
  return (
    <>
      <p className="m-0 max-w-[90ch] [overflow-wrap:anywhere]">
        <b className="font-medium">{found.headline}</b> {found.why}
      </p>
      <Facts
        env={env}
        where={{ problem: problem.id }}
        label="What it rests on"
        facts={found.evidence}
      />
      {onLook && found.needs ? (
        <GoOn needs={found.needs} busy={busy} onLook={onLook} />
      ) : found.needs ? (
        <Said>Still needed: {found.needs}</Said>
      ) : null}
      {ask && !busy ? <Offers env={env} ask={ask} /> : null}
      {problem.finding?.only_you ? (
        <Said>
          Only you see this, because Flo looked at rows. A note shows it to
          everyone who opens the problem.
        </Said>
      ) : null}
      <div className="flex flex-wrap items-center gap-1.5">
        {kept ? (
          <Said as="span" className="mr-1.5">
            Kept as a note.
          </Said>
        ) : mayWrite ? (
          <Button
            size="sm"
            variant="outline"
            disabled={Boolean(changing.busy)}
            onClick={() =>
              void changing.change({
                do: 'notes',
                text: note,
                by_assistant: problem.finding?.from_assistant ?? true,
              })
            }
          >
            Keep as a note
          </Button>
        ) : null}
        {shows && state?.chat ? (
          <Button
            size="sm"
            variant="ghost"
            onClick={() => openChat({ problem: problem.id })}
          >
            Ask more about this
          </Button>
        ) : null}
        {onLook ? (
          <Button
            size="sm"
            variant="ghost"
            disabled={busy}
            onClick={() => void onLook()}
          >
            Look again
          </Button>
        ) : null}
      </div>
    </>
  )
}

/** What only a person can say, and the way to have it look again with that. */
function GoOn({
  needs,
  busy,
  onLook,
}: {
  needs: string
  busy: boolean
  onLook: (text: string) => Promise<void>
}) {
  const [text, setText] = React.useState('')
  return (
    <form
      className="flex flex-col gap-1.5"
      onSubmit={(event) => {
        event.preventDefault()
        if (text.trim()) void onLook(`${needs} ${text.trim()}`)
      }}
    >
      <Said>Only a person can say: {needs}</Said>
      <div className="flex gap-2">
        <Input
          aria-label={needs}
          placeholder="What you know about it. No passwords, please"
          maxLength={2000}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <Button type="submit" variant="outline" disabled={busy || !text.trim()}>
          Go on with this
        </Button>
      </div>
    </form>
  )
}

/** What it offers to do, for the person who asked. */
function Offers({ env, ask }: { env: Env; ask: string }) {
  const { value } = useRead(['asked', env, ask], () =>
    getAsk({ data: { env, id: ask } }),
  )
  const offers = chatPartsSchema.safeParse(value?.result ?? {}).data?.offers
  if (!value || !offers?.length) return null
  return (
    <>
      {offers.map((offer, number) => (
        <OfferCard
          key={`${ask}:${number}`}
          env={env}
          ask={ask}
          number={number}
          offer={offer}
          refused={false}
          tries
          onOver={() => void readProblemsAgain()}
        />
      ))}
    </>
  )
}

/** Whose changes to look through for one that a fact names. */
type Where = { problem: string } | { table: string }

/** Facts, each with the place where someone can check it. */
export function Facts({
  env,
  where,
  label,
  facts,
  onLeaveOut,
}: {
  env: Env
  where: Where
  label: string
  facts: Array<Evidence>
  onLeaveOut?: (fact: Evidence) => void
}) {
  const [open, setOpen] = React.useState<string>()
  if (!facts.length) return null
  // One that was left out takes its lines along.
  const shown = facts.some(({ source }) => source?.of === open) && open
  return (
    <div className="flex flex-col gap-2">
      <Lines label={label}>
        {facts.map((fact, at) => (
          <Line
            key={at}
            wraps
            mark={<Dot tone="neutral" />}
            aside={
              <span className="flex gap-3">
                {fact.source?.kind === 'change' ? (
                  <ShowChange
                    commit={fact.source.of}
                    open={open}
                    onOpen={setOpen}
                  />
                ) : (
                  <SeenAt env={env} source={fact.source} />
                )}
                {onLeaveOut ? (
                  <Button
                    type="button"
                    variant="link"
                    aria-label={`Leave out: ${fact.says}`}
                    onClick={() => onLeaveOut(fact)}
                  >
                    Leave out
                  </Button>
                ) : null}
              </span>
            }
          >
            {fact.says}
          </Line>
        ))}
      </Lines>
      {shown ? <CodeChanged env={env} where={where} commit={shown} /> : null}
    </div>
  )
}

const ShowChange = ({
  commit,
  open,
  onOpen,
}: {
  commit: string
  open?: string
  onOpen: (commit?: string) => void
}) => (
  <Button
    type="button"
    variant="link"
    aria-expanded={open === commit}
    onClick={() => onOpen(open === commit ? undefined : commit)}
  >
    Change
  </Button>
)

/** The page on which someone can check it. */
function SeenAt({ env, source }: { env: Env; source: Source | null }) {
  switch (source?.kind) {
    case 'run':
      return (
        <Link to="/runs/$runId" params={{ runId: source.of }} search={{ env }}>
          Log
        </Link>
      )
    case 'table':
      return (
        <Link
          to="/assets/$assetId"
          params={{ assetId: source.of }}
          search={{ env }}
        >
          Table
        </Link>
      )
    case 'problem':
      return <Link {...problemPlace(source.of, env)}>See it</Link>
    case 'query':
      return (
        <IfPage name="query">
          <Link to="/query" search={{ env, sql: source.of }}>
            Query
          </Link>
        </IfPage>
      )
    case 'file':
      return (
        <span className="font-mono text-[12px]" title={source.of}>
          {source.of.split('/').at(-1)}
        </span>
      )
    default:
      return null
  }
}

/** The lines of a change to the code, for people who may read it. */
function CodeChanged({
  env,
  where,
  commit,
}: {
  env: Env
  where: Where
  commit: string
}) {
  const read = useRead(
    problemKey(env, JSON.stringify(where), 'lines'),
    () =>
      'problem' in where
        ? getChangesBefore({ data: { env, id: where.problem, lines: true } })
        : getChangesOf({ data: { env, asset: where.table } }),
    true,
    { withPage: false },
  )
  if (!read.value) return <Said>{read.error ?? 'Looking…'}</Said>
  const files = read.value.items.filter((one) => one.commit === commit)
  if (!files.length)
    return <Said>It is no longer among the changes of that week.</Said>
  return (
    <div className="flex flex-col gap-2">
      {files.map(({ path, about, by, lines }) => (
        <div key={path}>
          <Said>
            {about}, by {by}, in {path}
          </Said>
          <div className="mt-1 max-h-72 overflow-auto rounded-md">
            <ChangedLines path={path} parts={partsOfPatch(lines ?? '')} />
          </div>
        </div>
      ))}
    </div>
  )
}
