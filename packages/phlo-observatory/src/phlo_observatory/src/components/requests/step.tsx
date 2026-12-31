/** One step of a request: what it is done to, what changes, and how it went. */
import { CommandLine } from '@/components/activity/command-line'
import { TextDiff } from '@/components/phlo/text-diff'
import { InstallChange } from '@/components/requests/install-change'
import { Badge } from '@/components/ui/badge'
import { Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { argumentWords, valueWords } from '@/lib/requests'
import { sentence } from '@/lib/words'
import type { RequestStep } from '@/lib/data/api/requests'
import type { Env } from '@/lib/data/types'

const states = {
  waiting: { tone: 'none', says: null },
  running: { tone: 'now', says: 'Being done now' },
  done: { tone: 'ok', says: 'Done' },
  failed: { tone: 'bad', says: 'Failed' },
  skipped: { tone: 'none', says: 'Not done' },
} as const

export function Step({
  env,
  step,
  alone,
  once,
}: {
  env: Env
  step: RequestStep
  /** It is the only one, so it needs no number. */
  alone: boolean
  /** What it answered, which phlo shows only now. */
  once: unknown
}) {
  const { tone, says } = states[step.state]
  return (
    <Block
      title={
        <span className="flex items-center gap-2">
          {says ? <StateMark tone={tone} /> : null}
          {alone ? step.title : `${step.number}. ${step.title}`}
        </span>
      }
      aside={
        <>
          <EndsBadge step={step} />
          {says}
        </>
      }
    >
      <StepBody env={env} step={step} once={once} />
    </Block>
  )
}

export const EndsBadge = ({ step }: { step: RequestStep }) =>
  step.ends ? (
    <Badge variant="warn" size="sm">
      {step.action === 'command_run'
        ? 'Can change anything'
        : 'Deletes, stops or replaces something'}
    </Badge>
  ) : null

/** What it is done to and what changes, without a title. */
export function StepBody({
  env,
  step,
  once,
}: {
  /** The environment of the page around it. */
  env: Env
  step: RequestStep
  /** What it answered, which phlo shows only now. */
  once: unknown
}) {
  // The target says that one already.
  const given = Object.entries(step.arguments).filter(
    ([, value]) => step.changes.length || valueWords(value) !== step.target,
  )
  return (
    <div className="flex flex-col gap-2.5">
      {step.target ? (
        <p className="m-0 font-mono text-[12.5px] [overflow-wrap:anywhere]">
          {step.target}
        </p>
      ) : null}
      {step.changes.length ? (
        <WhatChanges env={env} step={step} />
      ) : given.length ? (
        <Given given={given} />
      ) : null}
      <InstallChange env={env} step={step} />
      <Answer step={step} once={once} />
      <Details
        parts={[
          ['What phlo expects', step.foretold],
          [
            'What it was given',
            step.changes.length && given.length
              ? Object.fromEntries(given)
              : null,
          ],
          ['What came back', once === undefined ? step.result : null],
        ]}
      />
    </div>
  )
}

function WhatChanges({ env, step }: { env: Env; step: RequestStep }) {
  const elsewhere = step.arguments.env
  const isText = ({ before, after }: RequestStep['changes'][number]) =>
    [before, after].some((text) => text?.includes('\n'))
  const texts = step.changes.filter(isText)
  const short = step.changes.filter((change) => !isText(change))
  return (
    <>
      {typeof elsewhere === 'string' && elsewhere !== env ? (
        <Given given={[['env', elsewhere]]} />
      ) : null}
      {texts.map(({ label, before, after }) => (
        <TextDiff
          key={label}
          path={label}
          before={before}
          content={after ?? ''}
        />
      ))}
      {short.length ? (
        <Facts
          items={short.map(({ label, before, after }) => [
            // A column or a table keeps its name as it is.
            /[_./]/.test(label) ? label : sentence(label),
            <BeforeAfter key={label} before={before} after={after} />,
          ])}
        />
      ) : null}
    </>
  )
}

function BeforeAfter({
  before,
  after,
}: {
  before: string | null
  after: string | null
}) {
  return (
    <span className="flex flex-col">
      {before ? (
        <del className="text-muted-foreground">
          <span className="sr-only">Now: </span>
          {before}
        </del>
      ) : null}
      <ins className="no-underline">
        <span className="sr-only">Then: </span>
        {after || 'nothing'}
      </ins>
    </span>
  )
}

const Given = ({ given }: { given: Array<[string, unknown]> }) => (
  <Facts
    items={given.map(([name, value]) => {
      const words = valueWords(value)
      return [
        argumentWords(name),
        words.includes('\n') ? <Text key={name}>{words}</Text> : words,
      ]
    })}
  />
)

const Text = ({ children }: { children: string }) => (
  <pre className="m-0 max-h-80 overflow-auto rounded-lg bg-sunken px-3 py-2 font-mono text-[12px] leading-relaxed whitespace-pre-wrap">
    {children}
  </pre>
)

/** The exact words between phlo and the action, for someone who looks into it. */
function Details({ parts }: { parts: Array<[title: string, value: unknown]> }) {
  const there = parts.filter(([, value]) => value !== null)
  return there.length ? (
    <Fold
      title={<span className="text-[12px] text-muted-foreground">Details</span>}
    >
      <div className="flex flex-col gap-2.5">
        {there.map(([title, value]) => (
          <div key={title} className="flex flex-col gap-1">
            <span className="text-[12px] text-muted-foreground">{title}</span>
            <Text>{valueWords(value)}</Text>
          </div>
        ))}
      </div>
    </Fold>
  ) : null
}

function Answer({ step, once }: { step: RequestStep; once: unknown }) {
  return (
    <>
      <Said tone={step.state === 'failed' ? 'bad' : 'quiet'}>
        {step.said ? sentence(step.said) : null}
      </Said>
      {once === undefined ? null : (
        <Notice tone="warn" className="flex flex-col gap-2">
          <span>
            Copy this now. phlo shows it only to you, and only for a few
            minutes.
          </span>
          <CommandLine command={valueWords(once)} prompt="" what="it" />
        </Notice>
      )}
    </>
  )
}
