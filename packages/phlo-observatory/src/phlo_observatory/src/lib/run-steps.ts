/** What a run did, one step for each of its tables, or for each part of the only one. */
import { cameTo } from './work'
import { sentence, stageName, tableName } from './words'
import type { RunStory } from './data/api/activity'
import type { StepState } from './data/api/host'

type RunTable = RunStory['tables'][number]

const states: Record<RunTable['state'], StepState> = {
  worked: 'worked',
  failed: 'failed',
  held: 'not_reached',
  running: 'running',
  waiting: 'coming',
  cancelled: 'stopped',
}

const order: Array<StepState> = [
  'worked',
  'failed',
  'stopped',
  'running',
  'coming',
  'not_reached',
]
// After every real time.
const late = '9999'

const wrong = ({ reason }: RunTable, over: boolean) =>
  [reason && sentence(reason), over ? '' : 'phlo tries it again']
    .filter(Boolean)
    .join('. ')

function about(table: RunTable, over: boolean) {
  const { state, stages, ...counts } = table
  if (state === 'worked') return cameTo(counts).join(', ')
  if (state === 'failed') return wrong(table, over)
  if (state === 'held') return 'It keeps the data it had'
  const doing = stages.find((stage) => stage.state === 'running')
  return state === 'running' && doing ? stageName(doing.name) : null
}

export function runSteps({ run, tables }: RunStory) {
  const only = tables.length === 1 ? tables[0] : undefined
  const over = run.ended_at !== null
  if (only && only.stages.length > 1)
    return only.stages.map(({ name, state, duration_seconds: seconds }) => ({
      key: name,
      name: stageName(name),
      about: state === 'failed' ? wrong(only, over) : null,
      state:
        state === 'not_run'
          ? over
            ? ('not_reached' as const)
            : ('coming' as const)
          : state,
      seconds,
    }))
  // In the order that things went, with what still waits after them.
  return tables
    .toSorted(
      (a, b) =>
        (a.finished_at ?? late).localeCompare(b.finished_at ?? late) ||
        order.indexOf(states[a.state]) - order.indexOf(states[b.state]),
    )
    .map((table) => ({
      key: table.asset_id,
      name: tableName(table.asset_id),
      about: about(table, over),
      state: states[table.state],
      seconds: table.duration_seconds,
    }))
}
