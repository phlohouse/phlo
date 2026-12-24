/** Whether everything the pages need is there, and what to do about what is not. */
import { PanelUnavailable } from '@/components/phlo/states'
import { Mono } from '@/components/phlo/status'
import { QueryPreviewStatus } from '@/components/query/preview-status'
import { FactGrid } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Line, Lines, ListPad, ListStrip } from '@/components/ui/split'
import { sentence } from '@/lib/words'
import type { MarkTone } from '@/components/ui/marks'
import type { getShell } from '@/lib/data/api/core'
import type { optionalRead } from '@/lib/data/api/client'
import type { getReadiness } from '@/lib/data/api/readiness'

export type ReadinessRead = Awaited<
  ReturnType<typeof optionalRead<Awaited<ReturnType<typeof getReadiness>>>>
>
type Binding = Awaited<ReturnType<typeof getShell>>['environmentBinding']

const nameOf = (capability: string) => capability.replaceAll('_', ' ')

const tones: Partial<Record<string, MarkTone>> = {
  ready: 'ok',
  unavailable: 'bad',
  degraded: 'warn',
}

const checksOf = (readiness: ReadinessRead) =>
  readiness.state === 'available'
    ? Object.entries(readiness.data.capabilities)
    : []

/** What is not ready, for the top of the page. */
export function NotReady({ readiness }: { readiness: ReadinessRead }) {
  const problems = checksOf(readiness).flatMap(([name, checks]) =>
    checks
      .filter(({ state }) => state === 'unavailable' || state === 'degraded')
      .map((check) => ({ name, check })),
  )
  return problems.length ? (
    <ListPad className="flex flex-col gap-2">
      {problems.map(({ name, check }) => (
        <PanelUnavailable
          key={`${name}:${check.reason_code}`}
          title={nameOf(name)}
          status={check.state}
          message={`${check.message} ${check.remediation}\nReason: ${check.reason_code}.`}
        />
      ))}
    </ListPad>
  ) : null
}

export function Connections({
  env,
  binding,
  readiness,
}: {
  env: string
  binding: Binding
  readiness: ReadinessRead
}) {
  return (
    <>
      <ListStrip title={`Where ${env} connects`} />
      <ListPad>
        <FactGrid
          items={[
            [
              'Pipelines',
              <Mono>{binding.dagsterLocation ?? 'Not reported'}</Mono>,
            ],
            ['Tables', <Mono>{binding.nessieRef ?? 'Not reported'}</Mono>],
          ]}
        />
      </ListPad>
      <ListStrip title="What the pages need" />
      {readiness.state === 'unavailable' ? (
        <ListPad>
          <PanelUnavailable
            title="What the pages need"
            message={readiness.error}
          />
        </ListPad>
      ) : null}
      <Lines label="What the pages need" lined>
        {checksOf(readiness)
          .filter(([name]) => name !== 'query_preview')
          .flatMap(([name, checks]) =>
            checks.map((check) => (
              <Line
                key={`${name}:${check.reason_code}:${check.message}`}
                mark={<StateMark tone={tones[check.state] ?? 'none'} />}
                aside={check.message}
              >
                {sentence(nameOf(name))}
              </Line>
            )),
          )}
      </Lines>
      {checksOf(readiness)
        .filter(([name]) => name === 'query_preview')
        .map(([name, checks]) => (
          <ListPad key={name}>
            <QueryPreviewStatus checks={checks} />
          </ListPad>
        ))}
    </>
  )
}
