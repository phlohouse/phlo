/** The teams, and someone's own lists, down the side of the tables page. */
import { Link } from '@tanstack/react-router'
import { cn } from '@/lib/utils'
import { number, teamName } from '@/lib/words'
import { Dot } from '@/components/phlo/status'
import { Select } from '@/components/ui/select'
import type { z } from 'zod'
import type {
  TableList,
  TablePage,
  tableSortSchema,
  tableStandingSchema,
} from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'
import type * as React from 'react'

type TablesChoice = {
  q?: string
  state?: z.infer<typeof tableStandingSchema>
  sort?: z.infer<typeof tableSortSchema>
  team?: string
  list?: string
}

function Heading({ children }: { children: React.ReactNode }) {
  return (
    <h2 className="m-0 px-2.5 pb-1.5 text-[12.5px] font-normal text-muted-foreground">
      {children}
    </h2>
  )
}

function Entry({
  env,
  picked,
  to,
  count,
  attention = 0,
  children,
}: {
  env: Env
  picked: boolean
  to: TablesChoice
  count: number
  attention?: number
  children: string
}) {
  return (
    <li>
      <Link
        to="/assets"
        search={{ env, ...to }}
        aria-current={picked ? 'true' : undefined}
        className={cn(
          'flex h-[34px] items-center gap-2 rounded-lg px-2.5 text-[13px] text-text-2 hover:bg-soft hover:text-foreground',
          picked && 'bg-nav-on text-foreground',
        )}
      >
        <span className="truncate" title={children}>
          {children}
        </span>
        {attention ? (
          <span
            role="img"
            aria-label={`${number(attention)} need attention`}
            title={`${number(attention)} need attention`}
            className="flex"
          >
            <Dot tone="bad" />
          </span>
        ) : null}
        <span className="ml-auto font-mono text-xs text-muted-foreground">
          {number(count)}
        </span>
      </Link>
    </li>
  )
}

export function TeamMenu({
  env,
  tables,
  lists,
  filters,
  team,
  list,
}: {
  env: Env
  tables: TablePage
  lists: Array<TableList> | null
  /** What is already chosen, which stays when someone picks another team. */
  filters: Omit<TablesChoice, 'team' | 'list'>
  team?: string
  list?: string
}) {
  return (
    <nav
      aria-label="Teams and lists"
      className="hidden min-h-0 flex-col gap-5 overflow-y-auto border-r border-line px-2.5 py-5 lg:flex"
    >
      <div>
        <Heading>Teams</Heading>
        <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
          <Entry
            env={env}
            picked={!team && !list}
            to={filters}
            count={tables.total}
          >
            Everyone
          </Entry>
          {tables.teams.map((row) => (
            <Entry
              key={row.team}
              env={env}
              picked={team === row.team}
              to={{ ...filters, team: row.team }}
              count={row.tables}
              attention={row.attention}
            >
              {teamName(row.team)}
            </Entry>
          ))}
        </ul>
      </div>
      <div>
        <Heading>Your lists</Heading>
        {lists?.length ? (
          <ul className="m-0 flex list-none flex-col gap-0.5 p-0">
            {lists.map((item) => (
              <Entry
                key={item.id}
                env={env}
                picked={list === item.id}
                to={{ ...filters, list: item.id }}
                count={item.tables.length}
              >
                {item.name}
              </Entry>
            ))}
          </ul>
        ) : (
          <p className="m-0 px-2.5 text-[12.5px] leading-normal text-muted-foreground">
            {lists
              ? 'Keep the tables you use together in a list. Only you see it.'
              : 'Your lists could not be read just now.'}
          </p>
        )}
      </div>
    </nav>
  )
}

/** The same choice on a small screen. */
export function TeamSelect({
  tables,
  lists,
  team,
  list,
  onPick,
}: {
  tables: TablePage
  lists: Array<TableList> | null
  team?: string
  list?: string
  onPick: (search: { team?: string; list?: string }) => void
}) {
  return (
    <Select
      aria-label="Team or list"
      className="w-full sm:w-[190px] lg:hidden"
      value={list ? `list:${list}` : team ? `team:${team}` : ''}
      onValueChange={(value) =>
        onPick({
          team: value.startsWith('team:') ? value.slice(5) : undefined,
          list: value.startsWith('list:') ? value.slice(5) : undefined,
        })
      }
      options={[
        { value: '', label: 'Every team' },
        ...tables.teams.map((row) => ({
          value: `team:${row.team}`,
          label: teamName(row.team),
        })),
        ...(lists ?? []).map((item) => ({
          value: `list:${item.id}`,
          label: item.name,
        })),
      ]}
    />
  )
}
