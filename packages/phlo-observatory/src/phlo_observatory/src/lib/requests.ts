/** What Observatory says about something that an agent asked for. */
import { listed, sentence } from './words'
import type { MarkTone } from '@/components/ui/marks'
import type {
  AgentRequest,
  RequestInShort,
  RequestState,
} from './data/api/requests'

export const waits = ({ state }: { state: RequestState }) =>
  state === 'pending' || state === 'paused'

/** Nothing more happens with it by itself. */
export const isDecided = (request: { state: RequestState }) =>
  !waits(request) && request.state !== 'running'

const programs: Partial<Record<string, string>> = {
  mcp: 'MCP',
  chat: 'Ask phlo',
  api: 'the API',
  observatory: 'Observatory',
}

export const throughWords = (through: string) => programs[through] ?? through

type Asked = Pick<
  AgentRequest,
  'state' | 'by_itself' | 'ahead' | 'decided_name' | 'undone_by' | 'through'
>

const tones: Record<RequestState, MarkTone> = {
  pending: 'warn',
  paused: 'warn',
  running: 'now',
  done: 'ok',
  failed: 'bad',
  rejected: 'none',
  stopped: 'none',
  expired: 'none',
}
export const requestTone = (state: RequestState) => tones[state]

const by = (name: string | null) => (name ? ` by ${name}` : '')

/** "Approved by Ana, and done" */
export function stateWords({
  state,
  by_itself: alone,
  ahead,
  decided_name: name,
  undone_by: undone,
  through,
}: Asked) {
  const approved = alone
    ? 'Ran by itself'
    : `Approved${ahead ? ' ahead' : ''}${by(name)}`
  const said: Record<RequestState, string> = {
    pending: 'Waits for a person',
    paused: 'Stopped to ask before the next step',
    running: alone ? 'Running by itself' : `${approved}, and being done now`,
    done: undone ? 'Undone' : alone ? approved : `${approved}, and done`,
    failed: alone ? 'Ran by itself, and failed' : `${approved}, and failed`,
    rejected: `${through === 'chat' ? 'Dismissed' : 'Rejected'}${by(name)}`,
    stopped: `Stopped${by(name)}`,
    expired: 'Nobody decided within a week',
  }
  return said[state]
}

/** What it is about, on one line of a list. */
export const about = ({ steps }: Pick<RequestInShort, 'steps'>) =>
  steps.length > 1
    ? listed(steps.map(({ title }) => title))
    : (steps[0]?.target ?? '')

/** What the button that approves it says. */
export function approveWords({ state, steps }: AgentRequest) {
  const next = steps.find((step) => step.state === 'waiting')
  if (state === 'paused' && next) return `Go on with step ${next.number}`
  if (steps.length === 2) return 'Do both steps'
  return steps.length > 1 ? `Do all ${steps.length} steps` : steps[0].title
}

/** What the button that says no says. In the chat it only puts a suggestion away. */
export const refuseWords = ({ state, through }: AgentRequest) =>
  state === 'paused' ? 'Stop here' : through === 'chat' ? 'Dismiss' : 'Reject'

/** "Environment" for `env`, "Access key" for `access_key`. */
export const argumentWords = (name: string) =>
  name === 'env'
    ? 'Environment'
    : sentence(name.replaceAll(/[._]/g, ' ').toLowerCase())

/** An argument or an answer as someone reads it. */
export function valueWords(value: unknown): string {
  if (typeof value === 'string') return value
  if (value === null) return 'nothing'
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  if (Array.isArray(value) && value.every((one) => typeof one === 'string'))
    return value.join(', ')
  return JSON.stringify(value, null, 2)
}
