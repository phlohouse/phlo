/** One thing that an agent asked for, with everything a person needs to decide about it. */
import * as React from 'react'
import { useActs } from '@/components/changes/use-change'
import { SigningNote, useSigning } from '@/components/phlo/signing'
import { Step } from '@/components/requests/step'
import { Button } from '@/components/ui/button'
import { CheckLine } from '@/components/ui/checkbox'
import { Bullets } from '@/components/host/change-dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input, Textarea } from '@/components/ui/input'
import { StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import { Block, PickHeader } from '@/components/ui/split'
import { decideAgentRequest, undoAgentRequest } from '@/lib/data/api/requests'
import {
  approveWords,
  argumentWords,
  refuseWords,
  requestTone,
  stateWords,
  throughWords,
  waits,
} from '@/lib/requests'
import { useTimeZone, whenWords } from '@/lib/time'
import type { Acts } from '@/components/changes/use-change'
import type { AgentRequest } from '@/lib/data/api/requests'
import type { Env } from '@/lib/data/types'

export function RequestPane({
  env,
  request,
  now,
  onUndone,
  ...steps
}: {
  env: Env
  request: AgentRequest
  now: string
  /** Shows the request that takes this one back. */
  onUndone: (id: string) => void
  onBack: () => void
  previous?: () => void
  next?: () => void
}) {
  const zone = useTimeZone()
  const { decided_at: decided, steps: all } = request
  return (
    <>
      <PickHeader
        mark={<StateMark tone={requestTone(request.state)} />}
        title={request.title}
        {...steps}
      >
        {request.asked_name} asked through {throughWords(request.through)}{' '}
        {whenWords(request.asked_at, zone, now)}. {stateWords(request)}
        {decided && !waits(request) ? ` ${whenWords(decided, zone, now)}` : ''}.
      </PickHeader>
      <Block title="Why">
        <p className="m-0 whitespace-pre-line [overflow-wrap:anywhere]">
          {request.why}
        </p>
        {request.reason ? (
          <Said className="mt-1.5">What was said: {request.reason}</Said>
        ) : null}
      </Block>
      {all.map((step) => (
        <Step
          key={step.number}
          env={env}
          step={step}
          alone={all.length === 1}
          once={request.shown_once[String(step.number)]}
        />
      ))}
      <RequestActs
        env={env}
        request={request}
        onUndone={({ id }) => onUndone(id)}
      />
    </>
  )
}

/** What a person can do about it: decide, or take it back. */
export function RequestActs({
  env,
  request,
  onDecided,
  onUndone,
}: {
  env: Env
  request: AgentRequest
  /** With the request as it is after the decision. */
  onDecided?: (request: AgentRequest) => void
  /** With the request that takes this one back. */
  onUndone: (request: AgentRequest) => void
}) {
  const acts = useActs()
  const back = request.way_back
  return (
    <>
      {waits(request) ? (
        <Decide
          key={request.steps.find(({ state }) => state === 'waiting')?.number}
          env={env}
          request={request}
          acts={acts}
          onDecided={onDecided}
        />
      ) : null}
      {back ? (
        <Undo steps={back} busy={acts.busy}>
          <Button
            variant="outline"
            disabled={acts.busy}
            onClick={() =>
              void acts.act(async () =>
                onUndone(
                  await undoAgentRequest({ data: { env, id: request.id } }),
                ),
              )
            }
          >
            Undo it
          </Button>
        </Undo>
      ) : null}
      {acts.error ? (
        <Notice tone="bad" strip>
          {acts.error}
        </Notice>
      ) : null}
    </>
  )
}

function Undo({
  steps,
  busy,
  children,
}: {
  steps: Array<string>
  busy: boolean
  children: React.ReactNode
}) {
  return (
    <Block title="Undo" aside={busy ? 'Undoing it' : null}>
      <div className="flex flex-col items-start gap-2">
        <Bullets points={[...new Set(steps)]} />
        {children}
      </div>
    </Block>
  )
}

type Deciding = {
  env: Env
  request: AgentRequest
  acts: Acts
  onDecided?: (request: AgentRequest) => void
}

/** Remembers nothing: a secret that someone typed is gone once they leave. */
function Decide({ env, request, acts, onDecided }: Deciding) {
  const signing = useSigning()
  const next = request.steps.find(({ state }) => state === 'waiting')
  const [words, setWords] = React.useState(next?.sign_with ?? '')
  const [secrets, setSecrets] = React.useState<Record<string, string>>({})
  const [runAll, setRunAll] = React.useState(false)
  if (!next) return null
  const signs = next.sign_with !== null
  const later = request.steps.filter(
    ({ state, number }) => state === 'waiting' && number > next.number,
  )
  const missing =
    (signs && (!words.trim() || !signing.allowed)) ||
    next.secrets.some((name) => !secrets[name] && !next.optional.includes(name))
  const decide = (
    decision: 'approve' | 'reject',
    more: {
      reason?: string
      words?: string
      secrets?: Record<string, string>
      run_all?: boolean
    },
  ) =>
    void acts.act(async () => {
      const now = await decideAgentRequest({
        data: { env, id: request.id, decision, ...more },
      })
      onDecided?.(now)
    })
  const approve = () =>
    decide('approve', {
      secrets,
      run_all: runAll,
      ...(signs && { words: words.trim() }),
    })
  return (
    <Block
      title={
        request.state === 'paused'
          ? `Before step ${next.number}`
          : 'Your decision'
      }
    >
      <div className="flex max-w-[640px] flex-col gap-3">
        {next.secrets.map((name) => (
          <Field key={name}>
            <FieldLabel optional={next.optional.includes(name)}>
              {argumentWords(name)}
            </FieldLabel>
            <Input
              type="password"
              autoComplete="new-password"
              value={secrets[name] ?? ''}
              onChange={({ target }) =>
                setSecrets({ ...secrets, [name]: target.value })
              }
            />
            <FieldDescription>
              Only you give this. Whoever asked never sees it.
            </FieldDescription>
          </Field>
        ))}
        {signs ? (
          <>
            <Field>
              <FieldLabel>Why you sign this</FieldLabel>
              <Textarea
                rows={2}
                value={words}
                onChange={({ target }) => setWords(target.value)}
              />
            </Field>
            <SigningNote />
          </>
        ) : null}
        {later.some(({ ends }) => ends) ? (
          <CheckLine checked={runAll} onCheckedChange={setRunAll}>
            Do not stop to ask before a step that deletes, stops or replaces
            something
          </CheckLine>
        ) : null}
        <Said>phlo does it as you, with your permissions.</Said>
        <div className="flex flex-wrap items-center gap-2">
          <Button disabled={acts.busy || missing} onClick={approve}>
            {acts.busy ? 'One moment' : approveWords(request)}
          </Button>
          <Refuse
            what={refuseWords(request)}
            busy={acts.busy}
            onRefuse={(reason) => decide('reject', reason ? { reason } : {})}
          />
        </div>
      </div>
    </Block>
  )
}

/** Says no, with or without a reason that whoever asked can use. */
function Refuse({
  what,
  busy,
  onRefuse,
}: {
  /** What the button says. */
  what: string
  busy: boolean
  onRefuse: (reason: string) => void
}) {
  const [asking, setAsking] = React.useState(false)
  const [reason, setReason] = React.useState('')
  return asking ? (
    <div className="flex basis-full flex-col gap-2">
      <Field>
        <FieldLabel optional>What should be different</FieldLabel>
        <Textarea
          rows={2}
          // reason: the person just pressed the button that opens it.
          // eslint-disable-next-line jsx-a11y/no-autofocus
          autoFocus
          value={reason}
          onChange={({ target }) => setReason(target.value)}
        />
        <FieldDescription>Whoever asked can read this.</FieldDescription>
      </Field>
      <span className="flex gap-2">
        <Button
          variant="destructive"
          disabled={busy}
          onClick={() => onRefuse(reason.trim())}
        >
          {what}
        </Button>
        <Button variant="ghost" onClick={() => setAsking(false)}>
          Go back
        </Button>
      </span>
    </div>
  ) : (
    <Button variant="outline" disabled={busy} onClick={() => setAsking(true)}>
      {what}
    </Button>
  )
}
