/** Who is on what stopped a run, in one line on the run itself. */
import { Link } from '@tanstack/react-router'
import { getReason } from '@/lib/data/api/activity'
import { useTimeZone, whenWords } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { counted } from '@/lib/words'
import { Face, nameOf } from '@/components/problems/people'
import { useProblemOfReason } from '@/components/problems/use-problem'
import type { Env } from '@/lib/data/types'

export function WhoIsOnRun({
  env,
  reason,
  now,
}: {
  env: Env
  /** What stopped it, by its id. */
  reason: string
  now: string
}) {
  const zone = useTimeZone()
  const { value: problem } = useProblemOfReason(env, reason)
  const { value: known } = useRead(['reason', env, '7d', reason], () =>
    getReason({ data: { env, id: reason, range: '7d' } }),
  )
  if (!problem) return null
  const { taker, taken_at: taken, ended_at: ended, issue } = problem
  const others = (known?.run_count ?? 1) - 1
  const more = [
    others > 0
      ? `The same problem stopped ${counted(others, 'other run')}.`
      : '',
    listed([
      problem.notes ? counted(problem.notes, 'note') : '',
      problem.paused ? `${counted(problem.paused, 'schedule')} paused` : '',
      issue ? issue.label : '',
    ]),
  ].filter(Boolean)
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-x-2 gap-y-1 border-b border-line px-3 py-1.5 text-[13px]">
      {taker ? <Face who={taker} over={Boolean(ended)} /> : null}
      <span>
        {ended
          ? `It’s over since ${whenWords(ended, zone, now)}.`
          : taker
            ? `${nameOf(taker)}${taker.you ? '’re' : ' is'} on it${taken ? `, since ${whenWords(taken, zone, now)}` : ''}.`
            : 'Nobody is on it yet.'}{' '}
        <span className="text-text-3">{more.join(' ')}</span>
      </span>
      <Link
        to="/runs/causes/$causeId"
        params={{ causeId: reason }}
        search={{ env }}
        className="ml-auto"
      >
        Open the problem
      </Link>
    </div>
  )
}

const listed = (parts: Array<string>) => {
  const said = parts.filter(Boolean)
  return said.length ? `${said.join(', ')}.` : ''
}
