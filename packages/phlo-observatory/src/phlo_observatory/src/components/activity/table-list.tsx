/** Lists the tables behind a number, by team, with a search for when there are hundreds. */
import * as React from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from '@tanstack/react-router'
import { getStandingTables } from '@/lib/data/api/activity'
import { useOwnQueryClient } from '@/lib/use-query-client'
import { counted, number, tableName, teamName } from '@/lib/words'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import type { Env } from '@/lib/data/types'

/** Table names as links, a few at first. */
export function TableLinks({
  tables,
  env,
  first = 30,
}: {
  tables: Array<string>
  env: Env
  first?: number
}) {
  const [all, setAll] = React.useState(false)
  const shown = all ? tables : tables.slice(0, first)
  const more = tables.length - shown.length
  return (
    <ul className="m-0 flex list-none flex-wrap gap-2 p-0">
      {shown.map((asset) => (
        <li key={asset} className="min-w-0">
          <Link
            to="/assets/$assetId"
            params={{ assetId: asset }}
            search={{ env }}
            title={asset}
            className="flex h-8 max-w-full items-center truncate rounded-full border border-border px-3 font-mono text-[12px] text-link hover:bg-soft"
          >
            {tableName(asset)}
          </Link>
        </li>
      ))}
      {more > 0 ? (
        <li>
          <button
            type="button"
            onClick={() => setAll(true)}
            className="flex h-8 cursor-pointer items-center rounded-full border border-dashed border-border-strong px-3 text-[12.5px] text-link hover:bg-soft"
          >
            {number(more)} more
          </button>
        </li>
      ) : null}
    </ul>
  )
}

export function TableListButton({
  env,
  title,
  filter,
  children,
}: {
  env: Env
  title: string
  filter: {
    state?: 'stopped' | 'late' | 'never_loaded'
    owned?: boolean
    teams?: Array<string>
  }
  children: React.ReactNode
}) {
  const [open, setOpen] = React.useState(false)
  const [q, setQ] = React.useState('')
  const tables = useQuery(
    {
      queryKey: ['standing-tables', env, filter],
      queryFn: () => getStandingTables({ data: { env, ...filter } }),
      enabled: open,
    },
    useOwnQueryClient(),
  )
  const needle = q.trim().toLowerCase()
  const teams = new Map<string, Array<string>>()
  for (const table of tables.data?.items ?? [])
    if (
      table.asset_id.toLowerCase().includes(needle) ||
      table.team.toLowerCase().includes(needle)
    )
      teams.set(table.team, [...(teams.get(table.team) ?? []), table.asset_id])
  return (
    <>
      <Button variant="link" size="sm" onClick={() => setOpen(true)}>
        {children}
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-w-[720px]">
          <DialogHeader>
            <DialogTitle className="text-sm font-medium">{title}</DialogTitle>
          </DialogHeader>
          <DialogBody className="flex max-h-[65vh] flex-col gap-4 overflow-y-auto">
            <Input
              type="search"
              aria-label="Find a table or team"
              placeholder="Find a table or team"
              value={q}
              onChange={(event) => setQ(event.target.value)}
            />
            {tables.isPending ? (
              <p role="status" className="m-0 text-[13px] text-text-3">
                Reading the tables…
              </p>
            ) : tables.isError ? (
              <p role="alert" className="m-0 text-[13px] text-bad-text">
                {tables.error.message}
              </p>
            ) : teams.size === 0 ? (
              <p className="m-0 text-[13px] text-text-3">
                {needle
                  ? `Nothing matches "${q}".`
                  : 'There are none any more.'}
              </p>
            ) : (
              [...teams].map(([team, names]) => (
                <section key={team} className="flex flex-col gap-2">
                  <h3 className="m-0 text-[13px] font-medium">
                    {teamName(team)}{' '}
                    <span className="font-normal text-muted-foreground">
                      {counted(names.length, 'table')}
                    </span>
                  </h3>
                  <TableLinks tables={names} env={env} />
                </section>
              ))
            )}
          </DialogBody>
        </DialogContent>
      </Dialog>
    </>
  )
}
