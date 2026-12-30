/** A problem in a list, in two lines, and the page that says more about it. */
import { linkOptions } from '@tanstack/react-router'
import { lasting, moment } from '@/lib/time'
import { counted, tableName } from '@/lib/words'
import { ReportMark, initialsOf, nameOf } from '@/components/problems/people'
import { StateMark } from '@/components/ui/marks'
import { PickLine } from '@/components/ui/split'
import type { Person, Problem } from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'

/** Who is on it, as a line shows them. Null keeps their place. */
export const faceOf = (taker: Person | null | undefined) =>
  taker
    ? { name: nameOf(taker), initials: initialsOf(taker.name), you: taker.you }
    : null

const picks = 'problem:'
export const problemPick = (id: string) => `${picks}${id}`
export const problemOfPick = (pick: string | undefined) =>
  pick?.startsWith(picks) ? pick.slice(picks.length) : undefined

/** Beside Home's list, where every problem has a place, also when it is over. */
export const problemPlace = (id: string, env: Env) =>
  linkOptions({ to: '/', search: { env, pick: problemPick(id) } })

/** The page of its reason while loads fail for it, because that says the most. */
export const problemLink = (
  { id, reason_id: reason, ended_at: ended }: Problem,
  env: Env,
) =>
  reason && !ended
    ? linkOptions({
        to: '/runs/causes/$causeId',
        params: { causeId: reason },
        search: { env },
      })
    : problemPlace(id, env)

export const ProblemMark = ({ kind }: Pick<Problem, 'kind'>) =>
  kind === 'report' ? (
    <ReportMark />
  ) : (
    <StateMark tone={kind === 'load' ? 'bad' : 'warn'} />
  )

export function problemSays(problem: Problem, zone: string, now: string) {
  const { kind, reporter, due_at: due, updated_at: updated } = problem
  const table = problem.tables[0] ? tableName(problem.tables[0]) : 'a table'
  switch (kind) {
    case 'report':
      return `${reporter ? nameOf(reporter) : 'Somebody'} reported it about ${table}.`
    case 'check':
      if (problem.ended_at) return `A check on ${table} failed.`
      return `A check on ${table} fails since ${moment(problem.began_at, zone, now)}. The load isn’t stopped.`
    case 'late':
      if (problem.ended_at) return `${table} came later than it should.`
      return [
        due ? `It should be there by ${moment(due, zone, now)}.` : '',
        updated ? `It shows data from ${moment(updated, zone, now)}.` : '',
      ]
        .filter(Boolean)
        .join(' ')
    case 'load':
      return `${counted(problem.table_count, 'table')} could not be loaded.`
  }
}

export function ProblemLine({
  problem,
  zone,
  now,
  ...line
}: {
  problem: Problem
  zone: string
  now: string
  picked: boolean
  onPick: () => void
}) {
  const { ended_at: ended, ended_by: by } = problem
  return (
    <PickLine
      mark={
        ended ? <StateMark tone="ok" /> : <ProblemMark kind={problem.kind} />
      }
      title={problem.title}
      who={faceOf(problem.taker)}
      when={lasting(ended ?? problem.began_at, now)}
      {...line}
    >
      {ended
        ? `${problemSays(problem, zone, now)} ${by ? `${nameOf(by)} solved it.` : 'All is well again.'}`
        : problemSays(problem, zone, now)}
    </PickLine>
  )
}
