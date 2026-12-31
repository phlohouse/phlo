/** What can wait: late tables, and what would make the project safer or easier to read. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getBackups } from '@/lib/data/api/backups'
import { getAlerts } from '@/lib/data/api/host'
import { getUpkeep } from '@/lib/data/api/upkeep'
import { remember, useRemembered } from '@/lib/remembered'
import { troubled, updateWords } from '@/lib/upkeep'
import { useRead } from '@/lib/use-read'
import { are, counted } from '@/lib/words'
import { TableListButton } from '@/components/activity/table-list'
import { useAssistant } from '@/components/ask/assistant'
import { SetupLink } from '@/components/ask/settings'
import { AlertsDialog } from '@/components/host/alerts'
import { Button } from '@/components/ui/button'
import { Line, Lines, ListStrip } from '@/components/ui/split'
import type { Activity } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'
import type { Upkeep } from '@/lib/data/api/upkeep'
import type { HomeView } from '@/lib/home'

const showsHelper = (env: Env) => `phlo:offer-assistant:${env}`

type Item = { id: string; says: string; does: React.ReactNode }

/** Tables that something is missing for, with a list of them to open. */
function tablesToSee(
  env: Env,
  { late }: HomeView,
  tables: Activity['tables'],
  domains: Array<string> | null,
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
            { state: 'late', domains: domains ?? undefined },
          ),
        ]
      : []),
    ...(unowned && !domains
      ? [
          see(
            'unowned',
            `${counted(unowned, 'table')} ${are(unowned, 'has', 'have')} no owner`,
            'Tables without an owner',
            { owned: false },
          ),
        ]
      : []),
    ...(plain && !domains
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

/** What phlo found or could not do by itself. */
const ofUpkeep = (env: Env, upkeep: Upkeep): Array<Item> => [
  ...troubled(upkeep).map(({ name, title }) => ({
    id: name,
    says: `${title}: it did not work the last time`,
    does: (
      <Link to="/upkeep" search={{ env, pick: name }}>
        See why
      </Link>
    ),
  })),
  ...(upkeep.update
    ? [
        {
          id: 'update',
          says: updateWords(upkeep.update),
          does: (
            <Link to="/upgrades" search={{ env }}>
              See what it brings
            </Link>
          ),
        },
      ]
    : []),
]

/** Whether nobody is told of trouble, and whether nothing is kept for when it is too late. */
function useUnguarded(env: Env) {
  // Only an admin gets an answer, and an unread one is no reason to suggest anything.
  const alerts = useRead(['home-alerts', env], () =>
    getAlerts({ data: { env } }),
  ).value
  const backups = useRead(['home-backups', env], () =>
    getBackups({ data: { env } }),
  ).value?.result
  const upkeep = useRead(['home-upkeep', env], () =>
    getUpkeep({ data: { env } }),
  ).value
  return {
    upkeep,
    admin: alerts !== null,
    quiet: alerts?.on === false,
    unsaved: backups?.backups.length === 0 && backups.schedule.state === 'off',
  }
}

export function Later({
  env,
  view,
  tables,
  domains,
  helperRuns,
}: {
  env: Env
  view: HomeView
  tables: Activity['tables']
  /** Null for everyone's. What is about the whole project is left out for some domains. */
  domains: Array<string> | null
  helperRuns: boolean
}) {
  const [asking, setAsking] = React.useState(false)
  const { admin, quiet, unsaved, upkeep } = useUnguarded(env)
  const { state: helper } = useAssistant()
  const offered = useRemembered(showsHelper(env), (kept) => kept !== false)
  const items = tablesToSee(env, view, tables, domains)
  if (unsaved && !domains)
    items.unshift({
      id: 'backups',
      says: 'There is no backup yet',
      does: (
        <Link to="/backups" search={{ env }}>
          Set up backups
        </Link>
      ),
    })
  if (admin && helper?.enabled === false && offered && !domains)
    items.push({
      id: 'assistant',
      says: 'A language model can help you write SQL',
      does: (
        <span className="flex items-center gap-3">
          <Button
            variant="link"
            size="sm"
            className="px-0 text-muted-foreground @two/page:px-0"
            onClick={() => remember(showsHelper(env), false)}
          >
            No thanks
          </Button>
          <SetupLink env={env} step="use">
            Set it up
          </SetupLink>
        </span>
      ),
    })
  if (quiet && !domains)
    items.unshift({
      id: 'alerts',
      says: 'Nobody is told when something fails',
      does: (
        <Button
          variant="link"
          size="sm"
          className="px-0 @two/page:px-0"
          onClick={() => setAsking(true)}
        >
          Turn alerts on
        </Button>
      ),
    })
  if (upkeep && !domains) items.unshift(...ofUpkeep(env, upkeep))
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
