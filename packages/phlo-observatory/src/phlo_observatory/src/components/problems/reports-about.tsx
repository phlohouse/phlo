/** What people reported about a table, above everything else about it, until it is solved. */
import * as React from 'react'
import { Link, getRouteApi } from '@tanstack/react-router'
import { lasting } from '@/lib/time'
import { counted } from '@/lib/words'
import { problemPlace } from '@/components/problems/line'
import { NoteDialog } from '@/components/problems/dialogs'
import { ReportMark, nameOf } from '@/components/problems/people'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import type { Asked } from '@/components/problems/dialogs'
import type { Problem } from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'

const appRoute = getRouteApi('/_app')

/** What this person just asked for, with where it went. */
export const AskedFor = ({
  asked,
  table,
}: {
  asked: Asked | undefined
  table: string
}) =>
  asked?.table === table ? (
    <Notice strip tone="ok">
      <span className="[overflow-wrap:anywhere]">
        You asked for something new: “{asked.title}”. See{' '}
        <a href={asked.issue.url} target="_blank" rel="noreferrer">
          {asked.issue.label}
        </a>{' '}
        in {asked.issue.tracker}.
      </span>
    </Notice>
  ) : null

export function ReportsAbout({ env, table }: { env: Env; table: string }) {
  const { problems } = appRoute.useLoaderData()
  const reports = (problems ?? []).filter(
    ({ kind, tables }) => kind === 'report' && tables.includes(table),
  )
  const [latest] = reports
  return latest ? (
    <Reported env={env} report={latest} others={reports.length - 1} />
  ) : null
}

function Reported({
  env,
  report,
  others,
}: {
  env: Env
  report: Problem
  others: number
}) {
  const [noting, setNoting] = React.useState(false)
  const mayNote = useActionPermission('v1_problem_note').allowed
  const { reporter, taker, title, began_at: began } = report
  return (
    <Notice strip tone="warn">
      <span className="flex flex-wrap items-center gap-x-2">
        <span>
          <span className="mr-1.5 inline-flex align-[-2px]">
            <ReportMark />
          </span>
          <b className="font-medium [overflow-wrap:anywhere]">
            {/[.!?]$/.test(title) ? title : `${title}.`}
          </b>{' '}
          {reporter ? nameOf(reporter) : 'Somebody'} reported it{' '}
          {lasting(began, new Date().toISOString())} ago.{' '}
          {taker
            ? `${nameOf(taker)} ${taker.you ? 'are' : 'is'} on it.`
            : 'Nobody is on it yet.'}
        </span>
        <Link {...problemPlace(report.id, env)}>See the problem</Link>
        {others ? (
          <span className="text-muted-foreground">
            Home has {counted(others, 'more report')} about it.
          </span>
        ) : null}
        {mayNote ? (
          <>
            <span className="text-muted-foreground">Seeing it too?</span>
            <Button variant="link" onClick={() => setNoting(true)}>
              Add a note
            </Button>
          </>
        ) : null}
      </span>
      <NoteDialog
        env={env}
        problem={report}
        open={noting}
        onClose={() => setNoting(false)}
      />
    </Notice>
  )
}
