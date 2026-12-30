/** What was wrong with a table before, however phlo came to know, and how it was solved. */
import { Link } from '@tanstack/react-router'
import { getProblemsOf } from '@/lib/data/api/problems'
import { lasting, moment, useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { ProblemMark, problemLink } from '@/components/problems/line'
import { nameOf } from '@/components/problems/people'
import { problemKey } from '@/components/problems/use-problem'
import { Badge } from '@/components/ui/badge'
import { Heading } from '@/components/ui/heading'
import { Ready } from '@/components/ui/ready'
import { DataTable } from '@/components/ui/table'
import type { Problem } from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'

/** A person's words, or that nobody had to do anything. */
function solution({ kind, ended_at: ended, solved, taker }: Problem) {
  if (!ended) return 'Not yet.'
  if (solved) return solved
  if (kind === 'report') return 'Nobody wrote it down.'
  return taker ? 'It works again.' : 'It worked again by itself.'
}

export function ProblemsItHad({ env, table }: { env: Env; table: string }) {
  const zone = useTimeZone()
  const read = useRead(problemKey(env, 'of', table), () =>
    getProblemsOf({ data: { env, asset: table } }),
  )
  const now = read.value?.observed_at ?? new Date().toISOString()
  // A table that never had one has nothing to say about it.
  if (read.value && !read.value.items.length) return null
  return (
    <>
      <Heading level={3} size="small">
        Problems it had
      </Heading>
      <Ready read={read} lines={3}>
        {({ items, next_cursor: more }) => (
          <DataTable
            label="Problems it had"
            stacks
            rowKey={({ id }) => id}
            rows={items}
            footer={more ? 'These are the latest 100.' : undefined}
            columns={[
              {
                key: 'since',
                head: 'Since',
                width: '120px',
                cell: (one) => moment(one.began_at, zone, now),
              },
              {
                key: 'problem',
                head: 'Problem',
                width: '270px',
                cell: (one) => (
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="flex w-3.5 shrink-0 justify-center">
                      <ProblemMark kind={one.kind} />
                    </span>
                    <Link
                      {...problemLink(one, env)}
                      className="truncate"
                      title={one.title}
                    >
                      {one.title}
                    </Link>
                  </span>
                ),
              },
              {
                key: 'took',
                head: 'Took',
                width: '90px',
                cell: (one) =>
                  one.ended_at ? (
                    lasting(one.began_at, one.ended_at)
                  ) : (
                    <Badge variant="warn">Open</Badge>
                  ),
              },
              {
                key: 'who',
                head: 'Who was on it',
                width: '130px',
                cell: ({ taker }) => (taker ? nameOf(taker) : 'Nobody'),
              },
              {
                key: 'how',
                head: 'How it was solved',
                width: '440px',
                cell: solution,
              },
            ]}
          />
        )}
      </Ready>
      <Heading level={3} size="small">
        Its loads
      </Heading>
    </>
  )
}
