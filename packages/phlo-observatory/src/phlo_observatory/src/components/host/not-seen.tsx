/** Stands where a look of the lakehouse's computer goes, until there is one. */
import { CommandLine } from '@/components/activity/command-line'
import { Notice, Said } from '@/components/ui/notice'
import { dayAndClock } from '@/lib/time'
import { sentence } from '@/lib/words'

type Look = {
  helper: { running: boolean }
  looking: boolean
  said: string | null
}

export function NotSeen({
  what,
  look: { helper, looking, said },
}: {
  /** What cannot be seen, such as "the backups". */
  what: string
  look: Look
}) {
  if (!helper.running)
    return (
      <Notice tone="warn" className="flex flex-col gap-2">
        <span>
          phlo cannot see {what} from here now: its helper on the lakehouse’s
          computer is not running. Start it in the project’s folder there.
        </span>
        <CommandLine command="phlo helper start" />
      </Notice>
    )
  return said && !looking ? (
    <Notice tone="bad">{sentence(said)}</Notice>
  ) : (
    <Said>Looking at {what}.</Said>
  )
}

/** Says so when what the page shows may be old, because nobody looks any more. */
export function SeenBefore({
  look: { helper, seen_at: at },
  zone,
}: {
  look: Look & { seen_at: string | null }
  zone: string
}) {
  return helper.running || !at ? null : (
    <Notice tone="warn" strip className="flex flex-col gap-2">
      <span>
        This is from {dayAndClock(at, zone)}. phlo’s helper on the lakehouse’s
        computer is not running, so it may be different now, and nothing can be
        changed from here. Start it in the project’s folder there.
      </span>
      <CommandLine command="phlo helper start" />
    </Notice>
  )
}

/** For a page that still knows how things are, but can change nothing. */
export function HelperGone() {
  return (
    <Notice tone="warn" strip className="flex flex-col gap-2">
      <span>
        phlo’s helper on the lakehouse’s computer is not running, so nothing can
        be changed from here. Start it in the project’s folder there.
      </span>
      <CommandLine command="phlo helper start" />
    </Notice>
  )
}
