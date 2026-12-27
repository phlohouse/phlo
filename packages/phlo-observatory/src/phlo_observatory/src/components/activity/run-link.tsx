/** The way to a run, or to the whole load when it is one of many days. */
import { Link } from '@tanstack/react-router'
import type * as React from 'react'
import type { ActivityRun } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

export function RunLink({
  env,
  run,
  ...props
}: {
  env: Env
  run: Pick<ActivityRun, 'run_id' | 'backfill'>
  title?: string
  className?: string
  children: React.ReactNode
}) {
  return run.backfill ? (
    <Link
      to="/runs/loads/$loadId"
      params={{ loadId: run.backfill.id }}
      search={{ env }}
      {...props}
    />
  ) : (
    <Link
      to="/runs/$runId"
      params={{ runId: run.run_id }}
      search={{ env }}
      {...props}
    />
  )
}
