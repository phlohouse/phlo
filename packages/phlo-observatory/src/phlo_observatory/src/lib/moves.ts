/** Says in words what a move to another stack changes, and how one went. */
import { counted, listed, number } from './words'
import type { Tone } from './data/types'
import type { Stack, StackMove } from './data/api/moves'

export type Difference = { what: string; now: string; after: string }

const yes = (value: boolean) => (value ? 'Yes' : 'No')

/** What a stack is made of, a name and a value each. */
export const facts = (stack: Stack): Array<[string, string]> => [
  ['Tables', stack.tables],
  ['Files', stack.files],
  ['Answers SQL', stack.answers],
  ['New data can wait for approval', yes(stack.branches)],
  ['Runs in containers', yes(stack.containers)],
]

/** Each part of the two stacks, also those that stay the same. */
export function differences(now: Stack, after: Stack): Array<Difference> {
  const then = facts(after)
  return facts(now).map(([what, value], index) => ({
    what,
    now: value,
    after: then[index][1],
  }))
}

/** Why the project cannot move there now, or null. */
export const obstacle = ({ refuses, containers_run: run, name }: Stack) =>
  refuses ??
  (run === false
    ? `A ${name} runs in containers, and nothing on the lakehouse’s computer can run them now. Install Docker or Podman there, or start it.`
    : null)

export function outcome({
  state,
  tables,
  rows,
  views_not_made: views,
  error,
}: StackMove): { words: string; more?: string; tone: Tone } {
  switch (state) {
    case 'completed':
      return {
        words: `${counted(tables, 'table')} moved, with ${number(rows)} rows`,
        more: views.length
          ? `${listed(views)} could not be made there. Build the models behind them.`
          : undefined,
        tone: views.length ? 'warn' : 'ok',
      }
    case 'undone':
      return { words: 'Moved, and went back', tone: 'neutral' }
    case 'failed':
      return {
        words: 'Did not work',
        more: `The project stayed as it was.${error ? ` ${error}` : ''}`,
        tone: 'bad',
      }
    default:
      return {
        words: 'Did not finish',
        more: 'It is going on now, or it was cut off.',
        tone: 'warn',
      }
  }
}
