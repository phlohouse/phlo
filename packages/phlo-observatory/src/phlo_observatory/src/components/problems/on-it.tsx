/** Who is on a problem, what they did about it and what they wrote, on the problem itself. */
import * as React from 'react'
import { ExternalLinkIcon, PauseIcon } from 'lucide-react'
import { getProblemSchedules, removeProblemNote } from '@/lib/data/api/problems'
import { lasting, moment, useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { counted, ownerName } from '@/lib/words'
import { HandOverDialog, PauseDialog } from '@/components/problems/dialogs'
import { FoundOut } from '@/components/problems/found'
import { Face, nameInside, nameOf } from '@/components/problems/people'
import {
  problemKey,
  useProblemChange,
  useProblemOfReason,
} from '@/components/problems/use-problem'
import { useActionPermission } from '@/components/phlo/action-availability'
import { ActionButton } from '@/components/phlo/action-button'
import { Dot } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Block, BlockPair, Line, Lines } from '@/components/ui/split'
import type { Changing } from '@/components/problems/use-problem'
import type {
  Person,
  ProblemDetail,
  ProblemNote,
} from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'

type OnItProps = { env: Env; problem: ProblemDetail; now: string }

/** The same for what loads fail for, once phlo has noted it. */
export function OnItFor({
  env,
  reason,
  now,
}: {
  env: Env
  reason: string
  now: string
}) {
  const { value: problem, error } = useProblemOfReason(env, reason)
  if (problem) return <OnIt env={env} problem={problem} now={now} />
  return error ? (
    <Block title="Who’s on it">
      <Said data-check="unread">phlo can’t say now. {error}</Said>
    </Block>
  ) : null
}

export function OnIt({ env, problem, now }: OnItProps) {
  const changing = useProblemChange(env, problem.id)
  return (
    <>
      <FoundOut env={env} problem={problem} now={now} changing={changing} />
      <BlockPair>
        {problem.ended_at ? (
          <HowSolved problem={problem} now={now} />
        ) : (
          <Block title="Who’s on it">
            <WhoIsOnIt
              env={env}
              problem={problem}
              now={now}
              changing={changing}
            />
          </Block>
        )}
        <Block title="Notes" aside={problem.notes || null}>
          <Notes env={env} problem={problem} now={now} changing={changing} />
        </Block>
      </BlockPair>
    </>
  )
}

const until = {
  load: 'it works',
  check: 'it passes',
  late: 'it has loaded',
  report: 'it’s solved',
} satisfies Record<ProblemDetail['kind'], string>

const icon = 'mx-[3px] size-3.5 shrink-0 text-muted-foreground'

function TakerLine({
  taker,
  taken,
  now,
  changing: { busy, change },
  onHandOver,
}: {
  taker: Person
  taken: string | null
  now: string
  changing: Changing
  onHandOver: () => void
}) {
  const zone = useTimeZone()
  const { allowed } = useActionPermission('v1_problem_take')
  const doing = Boolean(busy)
  const mine = (
    <span className="flex gap-3">
      <Button variant="link" disabled={doing} onClick={onHandOver}>
        Hand over
      </Button>
      <Button
        variant="link"
        disabled={doing}
        onClick={() => void change({ do: 'let-go' })}
      >
        Let go
      </Button>
    </span>
  )
  const theirs = (
    <Button
      variant="link"
      disabled={doing}
      onClick={() => void change({ do: 'take', instead_of: taker.id })}
    >
      Take over
    </Button>
  )
  return (
    <Line
      mark={<Face who={taker} />}
      aside={allowed ? (taker.you ? mine : theirs) : null}
    >
      {nameOf(taker)}
      {taken ? (
        <span className="text-muted-foreground">
          , since {moment(taken, zone, now)}
        </span>
      ) : null}
    </Line>
  )
}

function PausedLine({
  problem,
  changing: { busy, change },
}: {
  problem: ProblemDetail
  changing: Changing
}) {
  const { allowed } = useActionPermission('v1_problem_start')
  return (
    <Line
      wraps
      mark={<PauseIcon className={icon} />}
      aside={
        allowed ? (
          <Button
            variant="link"
            disabled={Boolean(busy)}
            onClick={() => void change({ do: 'start' })}
          >
            {busy === 'start' ? 'Starting…' : 'Start now'}
          </Button>
        ) : null
      }
    >
      {counted(problem.paused, 'schedule')} paused until {until[problem.kind]}
    </Line>
  )
}

function WhoIsOnIt({
  env,
  problem,
  now,
  changing,
}: OnItProps & { changing: Changing }) {
  const { error } = changing
  const [asking, setAsking] = React.useState<'pause' | 'hand over'>()
  const { taker, taken_at: taken, issue, owner } = problem
  const waiting = useWaiting(env, problem.id)
  const failed = problem.paused_schedules.find((one) => one.error)
  return (
    <div className="flex flex-col gap-2">
      {taker || problem.paused || issue ? (
        <Lines label="Who’s on it">
          {taker ? (
            <TakerLine
              taker={taker}
              taken={taken}
              now={now}
              changing={changing}
              onHandOver={() => setAsking('hand over')}
            />
          ) : null}
          {problem.paused ? (
            <PausedLine problem={problem} changing={changing} />
          ) : null}
          {issue ? (
            <Line mark={<ExternalLinkIcon className={icon} />}>
              <a href={issue.url} target="_blank" rel="noreferrer">
                {issue.label}
              </a>{' '}
              in {issue.tracker}
            </Line>
          ) : null}
        </Lines>
      ) : null}
      {taker ? null : (
        <Said>Nobody yet. Take it so others don’t start too.</Said>
      )}
      {owner && problem.kind !== 'load' ? (
        <Said>{ownerName(owner)} looks after the table.</Said>
      ) : null}
      {failed ? (
        <Said tone="bad">
          Not every schedule could be paused or started. {failed.error}
        </Said>
      ) : null}
      {error ? <Said tone="bad">{error}</Said> : null}
      <WhatToDo
        problem={problem}
        waits={waiting.length > 0}
        changing={changing}
        onPause={() => setAsking('pause')}
      />
      <PauseDialog
        env={env}
        problem={problem}
        schedules={waiting}
        now={now}
        open={asking === 'pause'}
        onClose={() => setAsking(undefined)}
      />
      <HandOverDialog
        env={env}
        problem={problem}
        open={asking === 'hand over'}
        onClose={() => setAsking(undefined)}
      />
    </div>
  )
}

function WhatToDo({
  problem,
  waits,
  changing: { busy, change },
  onPause,
}: {
  problem: ProblemDetail
  /** Schedules build from it, and this person may pause them. */
  waits: boolean
  changing: Changing
  onPause: () => void
}) {
  const { taker } = problem
  return (
    <div className="flex flex-wrap items-center gap-x-1.5 gap-y-2 empty:hidden">
      {taker ? null : (
        <ActionButton
          variant="outline"
          operation="v1_problem_take"
          disabled={Boolean(busy)}
          onClick={() => void change({ do: 'take' })}
        >
          {busy === 'take' ? 'Taking it…' : 'I’ll take it'}
        </ActionButton>
      )}
      {waits ? (
        <Button variant="outline" disabled={Boolean(busy)} onClick={onPause}>
          <PauseIcon /> Pause what’s built from it
        </Button>
      ) : null}
      {taker?.you ? null : (
        <Button
          variant="link"
          disabled={Boolean(busy)}
          onClick={() =>
            void change({ do: 'watching', watching: !problem.watching })
          }
        >
          {problem.watching
            ? 'Don’t tell me when it’s over'
            : 'Tell me when it’s over'}
        </Button>
      )}
    </div>
  )
}

/** The schedules that run and build from what it holds up, for who may pause them. */
function useWaiting(env: Env, id: string) {
  const { allowed } = useActionPermission('v1_problem_pause')
  const { value } = useRead(
    problemKey(env, id, 'schedules'),
    () => getProblemSchedules({ data: { env, id } }),
    allowed,
  )
  return value?.items.filter(({ running }) => running) ?? []
}

const closed = {
  load: 'It worked again',
  check: 'The check passed again',
  late: 'It loaded again',
  report: 'Solved',
} satisfies Record<ProblemDetail['kind'], string>

function HowSolved({ problem, now }: Omit<OnItProps, 'env'>) {
  const zone = useTimeZone()
  const { taker, began_at: began, ended_at: ended, ended_by: by } = problem
  if (!ended) return null
  const took = `, in ${lasting(began, ended)}`
  return (
    <Block title="How it was solved">
      <Lines label="How it was solved">
        {taker ? (
          <Line mark={<Face who={taker} over />}>
            {nameOf(taker)}
            <span className="text-muted-foreground">{took}</span>
          </Line>
        ) : null}
        <Line wraps mark={<Dot tone="ok" className="mx-1.5" />}>
          {closed[problem.kind]}
          {by && by.id !== taker?.id ? ` by ${nameInside(by)}` : ''}{' '}
          {whenWords(ended, zone, now)}
          {taker ? '' : took}
        </Line>
      </Lines>
      {problem.solved ? (
        <p className="m-0 pt-1.5 leading-normal whitespace-pre-wrap">
          {problem.solved}
        </p>
      ) : null}
      <Said className="pt-1.5">
        {problem.kind === 'report'
          ? 'It stays in the table’s History.'
          : 'phlo closed it by itself. If the same thing goes wrong again, it comes back with these notes.'}
      </Said>
    </Block>
  )
}

function Note({
  note: { by, by_assistant: assistant, at, text },
  zone,
  now,
  onRemove,
}: {
  note: ProblemNote
  zone: string
  now: string
  onRemove?: () => void
}) {
  return (
    <li className="group leading-snug">
      <span className="font-medium">{assistant ? 'Ask phlo' : nameOf(by)}</span>{' '}
      <span className="text-[12.5px] text-muted-foreground">
        {moment(at, zone, now)}
        {assistant ? `, kept by ${by.you ? 'you' : by.name}` : ''}
      </span>
      {onRemove ? (
        <Button
          variant="link"
          className="ml-2 text-[12.5px]"
          onClick={onRemove}
          aria-label={`Take out the note of ${moment(at, zone, now)}`}
        >
          Take out
        </Button>
      ) : null}
      <div className="whitespace-pre-wrap text-text-2 [overflow-wrap:anywhere]">
        {text}
      </div>
    </li>
  )
}

const shownBefore = 3

function Notes({
  env,
  problem,
  now,
  changing: { busy, error, change, run },
}: OnItProps & { changing: Changing }) {
  const zone = useTimeZone()
  const [text, setText] = React.useState('')
  const mayWrite = useActionPermission('v1_problem_note').allowed
  const before = problem.earlier
    .filter(({ notes, solved }) => notes.length || solved)
    .slice(0, shownBefore)
  const remove = (note: string) => () =>
    void run('notes', () =>
      removeProblemNote({ data: { env, id: problem.id, note } }),
    )
  return (
    <div className="flex flex-col gap-2">
      {problem.all_notes.length ? (
        <ul
          aria-label="Notes"
          className="m-0 flex list-none flex-col gap-2 p-0"
        >
          {problem.all_notes.map((note) => (
            <Note
              key={note.id}
              note={note}
              zone={zone}
              now={now}
              onRemove={note.by.you && mayWrite ? remove(note.id) : undefined}
            />
          ))}
        </ul>
      ) : null}
      {mayWrite ? (
        <form
          className="flex gap-2"
          onSubmit={(event) => {
            event.preventDefault()
            if (!text.trim()) return
            void change({ do: 'notes', text }).then((kept) => {
              if (kept) setText('')
            })
          }}
        >
          <Input
            aria-label="Add a note"
            placeholder="Add a note, for whoever looks next"
            maxLength={10_000}
            value={text}
            onChange={(event) => setText(event.target.value)}
          />
          {text.trim() ? (
            <Button type="submit" variant="outline" disabled={Boolean(busy)}>
              Add
            </Button>
          ) : null}
        </form>
      ) : problem.all_notes.length ? null : (
        <Said>None yet.</Said>
      )}
      {error && busy === undefined && text ? (
        <Said tone="bad">{error}</Said>
      ) : null}
      {before.map((time) => (
        <div key={time.id} className="flex flex-col gap-1 pt-1">
          <span className="text-[12.5px] text-muted-foreground">
            It went wrong before, {whenWords(time.began_at, zone, now)}
            {time.ended_at
              ? `, for ${lasting(time.began_at, time.ended_at)}`
              : ''}
          </span>
          <ul
            aria-label={`Notes of ${moment(time.began_at, zone, now)}`}
            className="m-0 flex list-none flex-col gap-1.5 border-l border-line p-0 pl-2.5"
          >
            {time.solved ? <li>{time.solved}</li> : null}
            {time.notes.map((note) => (
              <Note key={note.id} note={note} zone={zone} now={now} />
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}
