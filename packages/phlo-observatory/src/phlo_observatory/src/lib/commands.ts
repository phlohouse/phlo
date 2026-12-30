/** The commands Observatory shows that the lakehouse's computer runs for it, and what each does first. */
import type { HostAsk } from './use-host-job'

export type KnownCommand = HostAsk & {
  /** What someone should know before it runs. Without any, it only looks, and runs at once. */
  first?: Array<string>
  /** It hands out a shell or a password, so it runs only at the lakehouse's own computer. */
  onlyHere?: true
}

const NAME = String.raw`([A-Za-z0-9](?:[\w.-]*\w)?)`
const ASSET = String.raw`(\w(?:[\w./-]*\w)?)`
const PLACE = String.raw`([a-z-]+:${NAME.slice(1, -1)})`

/** After `phlo`, what runs it. Each is a kind of `phlo.hostjobs.kinds` that prints its answer. */
const known: Array<
  [pattern: string, run: (...words: Array<string>) => KnownCommand]
> = [
  [
    `logs --run ${NAME}( --diff| --verbose)?`,
    (run, more) => ({
      kind:
        more === ' --diff'
          ? 'runs.diff'
          : more === ' --verbose'
            ? 'runs.debug'
            : 'runs.log',
      details: { run },
    }),
  ],
  [
    `run ${ASSET}(?: --partition ${NAME})?`,
    (asset, partition) => ({
      kind: 'runs.again',
      details: { asset, partition: partition || null },
      first: ['The table is built again and shows the new data.'],
    }),
  ],
  [
    `try inspect ${NAME}`,
    (name) => ({ kind: 'tries.show', details: { name } }),
  ],
  [`why ${ASSET}`, (subject) => ({ kind: 'runs.why', details: { subject } })],
  [
    `change show ${NAME}`,
    (change) => ({ kind: 'changes.show', details: { change } }),
  ],
  [`try run ${ASSET}`, (model) => ({ kind: 'models.try', details: { model } })],
  [
    `secrets get ${NAME}`,
    (name) => ({ kind: 'secrets.show', details: { name }, onlyHere: true }),
  ],
  [
    `connect ${NAME} --show-secrets`,
    (client) => ({ kind: 'connect.show', details: { client }, onlyHere: true }),
  ],
  [
    'settings set terminal.enabled=true',
    () => ({
      kind: 'terminal.on',
      details: {},
      onlyHere: true,
      first: [
        'Administrators can then open a shell here. It can do all that the person who started phlo can.',
        'Before you let other computers open Observatory, turn on sign-in, or turn terminals off again under Settings.',
      ],
    }),
  ],
  ['secrets use --help', () => ({ kind: 'secrets.vaults', details: {} })],
  ['services ports', () => ({ kind: 'services.ports', details: {} })],
  [
    `packages search ${NAME}`,
    (word) => ({ kind: 'packages.search', details: { word } }),
  ],
  [
    'services upgrade --auth --output upgrade-plan.json',
    () => ({ kind: 'sign_in.plan', details: {} }),
  ],
  [
    'services upgrade --auth --apply upgrade-plan.json --confirm ([0-9a-f]{64})',
    (token) => ({
      kind: 'sign_in.apply',
      details: { token },
      first: [
        'The project’s files change as the plan says. Everyone has to sign in once the services start with them.',
        'You sign in as admin@phlo.localhost, unless the project names another address. The password is PHLO_SIGN_IN_PASSWORD in .phlo/secrets/.env on the lakehouse’s computer. Make sure that you can read it there.',
      ],
    }),
  ],
  [
    'services start',
    () => ({
      kind: 'services.start',
      details: {},
      first: [
        'Services that are not running start, and those with new settings start again. This page may be away for a minute.',
      ],
    }),
  ],
  [
    `services add ${NAME}`,
    (name) => ({
      kind: 'tools.add',
      details: { name },
      first: [
        'phlo downloads the tool if this computer does not have it, and starts it. If that fails, everything goes back to how it was.',
        'Tools, under Lakehouse, shows what else changes.',
      ],
    }),
  ],
  [
    `exports deliver ${ASSET}`,
    (asset) => ({
      kind: 'exports.deliver',
      details: { asset },
      first: ['The last file is sent again to every place that it goes to.'],
    }),
  ],
  [
    `storage clear ${PLACE}`,
    (place) => ({
      kind: 'storage.clear',
      details: { place },
      first: [
        place.startsWith('leftover:')
          ? 'The data that the removed tool left is deleted.'
          : 'What no project on this computer uses now is deleted. phlo gets it again when it is needed.',
        'You cannot undo this.',
      ],
    }),
  ],
]

/** How the lakehouse's computer runs this command, or null when it does not. */
export function knownCommand(command: string): KnownCommand | null {
  for (const [pattern, run] of known) {
    const found = new RegExp(`^phlo ${pattern}$`).exec(command)
    if (found) return run(...found.slice(1).map((word) => word ?? ''))
  }
  return null
}

/** The commands in some text that can run, each once, such as what a command says to do next. */
export function commandsIn(text: string): Array<string> {
  const found = known.flatMap(([pattern]) =>
    Array.from(
      text.matchAll(new RegExp(`(?<![\\w-])phlo ${pattern}(?![\\w/:-])`, 'g')),
      (match): [number, string] => [match.index, match[0]],
    ),
  )
  return [...new Set(found.toSorted(([a], [b]) => a - b).map(([, one]) => one))]
}
