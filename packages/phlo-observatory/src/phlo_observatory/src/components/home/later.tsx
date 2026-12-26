/** What can wait: late tables, and what would make the project safer or easier to read. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getBackups } from '@/lib/data/api/backups'
import { getAlerts } from '@/lib/data/api/host'
import { useRead } from '@/lib/use-read'
import { are, counted } from '@/lib/words'
import { TableListButton } from '@/components/activity/table-list'
import { AlertsDialog } from '@/components/host/alerts'
import { Button } from '@/components/ui/button'
import { Line, Lines, ListStrip } from '@/components/ui/split'
import type { Activity } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'
import type { HomeView } from '@/lib/home'

type Item = { id: string; says: string; does: React.ReactNode }

/** Tables that something is missing for, with a list of them to open. */
function tablesToSee(
  env: Env,
  { late }: HomeView,
  tables: Activity['tables'],
  teams: Array<string> | null,
): Array<Item> {
  const see = (
    id: string,
    says: string,
    title: string,
    filter: React.ComponentProps<typeof TableListButton>['filter'],
  ) => ({
    id,
    says,
    does: (
      <TableListButton env={env} title={title} filter={filter}>
        See which
      </TableListButton>
    ),
  })
  const [unowned, plain] = [tables.without_owner, tables.without_description]
  return [
    ...(late
      ? [
          see(
            'late',
            `${counted(late, 'table')} ${are(late)} late`,
            'Tables that are late',
            { state: 'late', teams: teams ?? undefined },
          ),
        ]
      : []),
    ...(unowned && !teams
      ? [
          see(
            'unowned',
            `${counted(unowned, 'table')} ${are(unowned, 'has', 'have')} no owner`,
            'Tables without an owner',
            { owned: false },
          ),
        ]
      : []),
    ...(plain && !teams
      ? [
          see(
            'undescribed',
            `${counted(plain, 'table')} ${are(plain, 'has', 'have')} no description`,
            'Tables without a description',
            { described: false },
          ),
        ]
      : []),
  ]
}

/** Whether nobody is told of trouble, and whether nothing is kept for when it is too late. */
function useUnguarded(env: Env) {
  // Only an admin gets an answer, and an unread one is no reason to suggest anything.
  const alerts = useRead(['home-alerts', env], () =>
    getAlerts({ data: { env } }),
  ).value
  const backups = useRead(['home-backups', env], () =>
    getBackups({ data: { env } }),
  ).value?.result
  return {
    quiet: alerts?.on === false,
    unsaved: backups?.backups.length === 0 && backups.schedule.state === 'off',
  }
}

export function Later({
  env,
  view,
  tables,
  teams,
  helperRuns,
  askAlerts,
}: {
  env: Env
  view: HomeView
  tables: Activity['tables']
  /** Null for everyone's. What is about the whole project is left out for some teams. */
  teams: Array<string> | null
  helperRuns: boolean
  /** Whether a link led here to turn alerts on. */
  askAlerts: boolean
}) {
  const [asking, setAsking] = React.useState(askAlerts)
  const { quiet, unsaved } = useUnguarded(env)
  const items = tablesToSee(env, view, tables, teams)
  if (unsaved && !teams)
    items.unshift({
      id: 'backups',
      says: 'There is no backup yet',
      does: (
        <Link to="/backups" search={{ env }}>
          Set up backups
        </Link>
      ),
    })
  if (quiet && !teams)
    items.unshift({
      id: 'alerts',
      says: 'Nobody is told when something fails',
      does: (
        <Button
          variant="link"
          size="sm"
          className="px-0 lg:px-0"
          onClick={() => setAsking(true)}
        >
          Turn alerts on
        </Button>
      ),
    })
  return (
    <>
      {items.length ? (
        <>
          <ListStrip title="When you have a minute" />
          <Lines label="When you have a minute" lined>
            {items.map(({ id, says, does }) => (
              <Line key={id} aside={does}>
                {says}
              </Line>
            ))}
          </Lines>
        </>
      ) : null}
      {asking ? (
        <AlertsDialog
          env={env}
          does="on"
          helperRuns={helperRuns}
          onClose={() => setAsking(false)}
        />
      ) : null}
    </>
  )
}
