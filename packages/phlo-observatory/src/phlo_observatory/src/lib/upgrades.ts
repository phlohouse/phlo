/** Says in words what an upgrade changes, and how one went. */
import { ago, day, moment } from './time'
import { counted, listed, sentence } from './words'
import type { Tone } from './data/types'
import type {
  Move,
  NewerPackages,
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

/** Says what newer packages bring, in a title and a line below it. */
export function newerWords(
  { from, to, packages, whats_new: notes }: NewerPackages,
  zone: string,
): { title: string; more: string } {
  if (from === to)
    return {
      title: counted(packages.length, 'newer package'),
      more: `phlo itself stays at ${to}.`,
    }
  return {
    title: `phlo ${from} to ${to}`,
    more:
      notes?.from_at && notes.to_at
        ? `Yours is from ${day(notes.from_at, zone)}, and this one is from ${day(notes.to_at, zone)}.`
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

export function headline(
  { release, plan, looked }: Upgrades,
  now: string,
): { title: string; more: string } {
  if (plan)
    return {
      title: `Upgrade phlo from ${plan.from} to ${plan.to}`,
      more: 'A backup is made first. Everything is offline while the new version goes in, these pages too.',
    }
  if (looked && looked.newest === release)
    return {
      title: `phlo ${release} is the newest`,
      more: `Someone looked ${ago(looked.at, now)}.`,
    }
  return {
    title: `This lakehouse runs phlo ${release}`,
    more: looked
      ? `The newest was ${looked.newest}, ${ago(looked.at, now)}. Look again to see what it would change.`
      : 'See whether there is a newer one, and what it would change here. Looking changes nothing.',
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
