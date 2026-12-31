/** One question that someone asked the model: what went out, word for word, and what came back. */
import { dayAndClock, span } from '@/lib/time'
import { counted, number, sentence } from '@/lib/words'
import { FactStrip } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import { Block, PickHeader } from '@/components/ui/split'
import type { RecordedAsk } from '@/lib/data/api/assistant'
import type { Steps } from '@/components/activity/cause'

const kinds: Record<string, string> = {
  chat: 'Chat',
  sql: 'Write SQL',
  fix: 'Fix SQL',
  descriptions: 'Draft descriptions',
  semantic_descriptions: 'Describe metrics',
  models: 'Suggest models',
  metrics: 'Suggest metrics',
  explain: 'Explain a run',
  look_into: 'Look into a problem',
  write_issue: 'Write an issue',
  write_solution: 'Write a solution',
  add_to_report: 'Add to a report',
  function: 'Read texts for SQL',
  test: 'Try it',
}

export const kindOf = ({ kind }: RecordedAsk) => kinds[kind] ?? sentence(kind)

const ends = {
  done: ['ok', 'Answered'],
  failed: ['bad', 'Did not work'],
  stopped: ['none', 'Stopped'],
  cut_off: ['none', 'Cut off when phlo started again'],
  working: ['now', 'Being answered'],
} as const

export const endOf = ({ state }: RecordedAsk) => ends[state]

const speakers: Record<string, string> = {
  person: 'Asked',
  model: 'The model wrote',
  tool: 'phlo looked up',
}

function Words({ children }: { children: string }) {
  return (
    <pre className="m-0 max-h-96 overflow-auto rounded-md bg-sunken p-2.5 font-mono text-[12px] leading-5 whitespace-pre-wrap [overflow-wrap:anywhere] text-text-2">
      {children}
    </pre>
  )
}

export function AskedDetail({
  ask,
  zone,
  ...steps
}: Steps & { ask: RecordedAsk; zone: string }) {
  const [tone, end] = endOf(ask)
  const last = ask.sent.at(-1)
  const took = ask.finished_at
    ? (Date.parse(ask.finished_at) - Date.parse(ask.asked_at)) / 1000
    : null
  return (
    <>
      <PickHeader
        mark={<StateMark tone={tone} />}
        title={ask.text || kindOf(ask)}
        {...steps}
      >
        {ask.text ? kindOf(ask) : null}
      </PickHeader>
      <FactStrip
        items={[
          ['Who', ask.role ? `${ask.person}, as ${ask.role}` : ask.person],
          ['When', dayAndClock(ask.asked_at, zone)],
          ['How it ended', took === null ? end : `${end} in ${span(took)}`],
          ['Tokens', number(ask.read + ask.wrote)],
        ]}
      />
      {ask.why ? (
        <Notice tone="bad" strip className="border-t-0">
          {ask.why}
        </Notice>
      ) : null}
      <Block title="What the model was shown">
        <p className="m-0">
          {ask.shown.length
            ? `${sentence(ask.shown.join(', '))}.`
            : 'Only the question.'}
        </p>
        <Said className="mt-1">
          {ask.kind === 'function'
            ? `${ask.model}, asked about each text by itself.`
            : `${ask.model}, asked ${counted(ask.sent.length, 'time')} for this. The last time has all of it.`}
        </Said>
      </Block>
      <Block title="Word for word">
        {last ? (
          <div className="flex flex-col gap-2">
            {last.turns.map((turn, index) => (
              <div key={index} className="flex flex-col gap-1">
                <span className="text-[12.5px] text-muted-foreground">
                  {speakers[turn.who] ?? sentence(turn.who)}
                </span>
                <Words>
                  {[
                    turn.text,
                    ...(turn.calls ?? []).map(
                      ({ name, given }) => `${name} ${JSON.stringify(given)}`,
                    ),
                  ]
                    .filter(Boolean)
                    .join('\n')}
                </Words>
              </div>
            ))}
            <Fold title="What phlo tells it about the job">
              <div className="pt-1.5">
                <Words>{last.task}</Words>
              </div>
            </Fold>
          </div>
        ) : (
          'Nothing went out.'
        )}
      </Block>
      {ask.said || ask.result ? (
        <Block title="What came back">
          <Words>
            {[ask.said, ask.result ? JSON.stringify(ask.result, null, 2) : '']
              .filter(Boolean)
              .join('\n\n')}
          </Words>
        </Block>
      ) : null}
    </>
  )
}
