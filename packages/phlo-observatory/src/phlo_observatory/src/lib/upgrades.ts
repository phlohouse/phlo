/** Says in words what an upgrade changes, and how one went. */
import { lasting, moment, whenWords } from './time'
import { counted, listed, sentence } from './words'
import type { Tone } from './data/types'
import type {
  Move,
  Upgrade,
  UpgradePlan,
  Upgrades,
  WhatsNew,
} from './data/api/upgrades'

/** What the sections of the release notes are called on a page. */
export const newest: Record<WhatsNew['sections'][number]['name'], string> = {
  Added: 'New',
  Changed: 'Changed',
  Deprecated: 'Going away later',
  Removed: 'Removed',
  Fixed: 'Fixed',
  Security: 'Security',
}

const minute = 60_000

/**
 * Whether to look for a newer phlo for someone who opens the page. What was found stays for an
 * hour, so that it is not taken away from someone who reads it and comes back.
 */
export function isDue(
  { release, not_possible: why, command, looked, plan, newer }: Upgrades,
  now: string,
) {
  if (why && !command) return false
  const found = plan ?? newer
  if (!looked || (!found && looked.newest !== release)) return true
  return Date.parse(now) - Date.parse(looked.at) > (found ? 60 : 10) * minute
}

/** Without the commit of a phlo that comes from Git: 0.20.0 (41572ff) is 0.20.0. */
export const plain = (version: string) => version.replace(/ \(.*\)$/, '')

/** Says what an upgrade brings, in a title and a line below it. */
export function newerWords({
  from,
  to,
  packages,
  whats_new: notes,
}: Pick<UpgradePlan, 'from' | 'to' | 'packages' | 'whats_new'>): {
  title: string
  more: string
} {
  if (from === to)
    return {
      title: counted(packages.length, 'newer package'),
      more: 'phlo itself is the newest already.',
    }
  const changes = notes?.sections.reduce((sum, { count }) => sum + count, 0)
  const name = plain(from) === plain(to) ? 'A newer phlo' : `phlo ${plain(to)}`
  return {
    title: changes ? `${name}, with ${counted(changes, 'change')}` : name,
    more:
      notes?.from_at &&
      notes.to_at &&
      Date.parse(notes.to_at) > Date.parse(notes.from_at)
        ? `It is ${lasting(notes.from_at, notes.to_at)} newer than yours.`
        : '',
  }
}

/** The version at the end of an image, such as 18.5 of postgres:18.5-alpine. */
export function imageVersion(image: string | null) {
  const tag = image?.split('@')[0]?.split('/').at(-1)?.split(':')[1]
  return tag ?? null
}

export type Point = { key: string; words: string; more?: string }

/** The images that move, without those that are phlo's own and move with it. */
export function imagePoints({
  images,
  reloaded,
  to,
}: UpgradePlan): Array<Point> {
  const major = new Set(reloaded.map(({ name }) => name))
  const own = (move: Move) => imageVersion(move.after) === to
  return images
    .filter((move) => !own(move))
    .map((move) => {
      const [before, after] = [move.before, move.after].map(imageVersion)
      const name = sentence(move.name)
      return {
        key: move.name,
        words:
          before && after && before !== after
            ? `${name} goes from ${before} to ${after}`
            : move.before
              ? `${name} gets a new image`
              : `${name} is new`,
        more: major.has(move.name)
          ? 'A big step. Its data is loaded again from the backup, and the old data is kept beside it.'
          : 'It reads the same data, so nothing is copied.',
      }
    })
}

/** What someone has to know before they start, besides the plan itself. */
export function warnings({ not_answering: down }: UpgradePlan) {
  return down.length
    ? [
        `${listed(down.map(sentence))} ${down.length === 1 ? 'is' : 'are'} not answering now. The upgrade does not wait for ${down.length === 1 ? 'it, or mend it' : 'them, or mend them'}.`,
      ]
    : []
}

/** What is known when there is nothing to upgrade to. */
export function headline(
  { release, looked }: Upgrades,
  zone: string,
  now: string,
): { title: string; more: string; newest: boolean } {
  if (looked && looked.newest === release)
    return {
      title: 'phlo is up to date',
      more: `phlo ${release} was the newest when this was checked ${whenWords(looked.at, zone, now)}.`,
      newest: true,
    }
  return {
    title: `This lakehouse runs phlo ${release}`,
    more: looked
      ? `The newest was ${looked.newest} ${whenWords(looked.at, zone, now)}. Check again to see what it would change.`
      : 'Nobody has checked for a newer one yet.',
    newest: false,
  }
}

const states: Record<Upgrade['state'], { words: string; tone: Tone }> = {
  planned: { words: 'Looked at, not done', tone: 'neutral' },
  in_progress: { words: 'Going on', tone: 'info' },
  interrupted: { words: 'Cut off before it was done', tone: 'bad' },
  applied: { words: 'Done', tone: 'ok' },
  aborted: { words: 'Stopped before anything changed', tone: 'warn' },
  failed: { words: 'Failed, and left as it was then', tone: 'bad' },
  rolled_back: { words: 'Undone', tone: 'neutral' },
  rollback_failed: { words: 'Failed, and could not be undone', tone: 'bad' },
}

function details(upgrade: Upgrade): Array<string> {
  const { error, not_started: down, state, tables_checked: tables } = upgrade
  return [
    ...(error ? [error] : []),
    ...(down.length
      ? [`Everything is back, but ${listed(down.map(sentence))} did not start.`]
      : []),
    ...(state === 'applied' && !error && tables
      ? [`${counted(tables, 'table')} checked, with the same rows as before.`]
      : []),
  ]
}

export function outcome(upgrade: Upgrade): {
  words: string
  tone: Tone
  more: string | null
} {
  const undone = upgrade.state === 'rolled_back' && upgrade.error
  return {
    ...states[upgrade.state],
    ...(undone
      ? {
          words: `It did not work, so phlo put ${upgrade.from} back`,
          tone: 'warn' as const,
        }
      : {}),
    more: details(upgrade).join('\n') || null,
  }
}

/** The upgrades that were started, newest first. */
export const done = (upgrades: Array<Upgrade>) =>
  upgrades.filter(({ state }) => state !== 'planned')

export const when = (upgrade: Upgrade, zone: string, now: string) =>
  moment(upgrade.started_at ?? upgrade.created_at, zone, now)
