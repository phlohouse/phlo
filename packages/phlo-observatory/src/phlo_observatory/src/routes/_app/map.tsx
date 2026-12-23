/** The map: what one table is built from, what uses it, and who would notice if it broke. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { PlayIcon } from 'lucide-react'
import { z } from 'zod'
import { getTableMap } from '@/lib/data/api/tables'
import { mapColumns } from '@/lib/map-layout'
import { updatedWords } from '@/lib/table-words'
import { useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { are, counted, number, tableName, teamName } from '@/lib/words'
import { PageTitle } from '@/components/activity/panel'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { MapDrawing, groupName } from '@/components/tables/map'
import { TablePicker } from '@/components/tables/table-picker'
import { Button, buttonVariants } from '@/components/ui/button'
import { Segmented } from '@/components/ui/toggle-group'
import type { MapNode } from '@/lib/map-layout'
import type { MapGroup, MapTable, TableMap } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

const searchSchema = z.object({
  table: z.string().max(512).optional().catch(undefined),
  back: z.number().int().min(1).max(10).optional().catch(undefined),
  reach: z.enum(['near', 'all']).optional().catch(undefined),
})

export const Route = createFileRoute('/_app/map')({
  validateSearch: searchSchema,
  loaderDeps: ({ search: { env, table, back } }) => ({ env, table, back }),
  loader: ({ deps }) => getTableMap({ data: deps }),
  head: () => ({ meta: [{ title: 'Map · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: MapPage,
})

function MapPage() {
  const map = Route.useLoaderData()
  const search = Route.useSearch()
  const navigate = Route.useNavigate()
  const zone = useTimeZone()
  useRefresh(60)
  const { env, reach = 'all' } = search
  const everything = reach === 'all'
  const centre = map.centre.asset_id
  const [picked, setPicked] = React.useState(centre)
  React.useEffect(() => setPicked(centre), [centre])
  const shown = mapColumns(map, everything).flatMap((column) => column.nodes)
  const node = shown.find(({ id }) => id === picked)
  const goTo = (table: string) =>
    void navigate({
      search: (previous) => ({ ...previous, table, back: undefined }),
    })
  const back = search.back ?? 1
  return (
    <>
      <PageHeader
        title="Map"
        actions={
          <Segmented
            aria-label="How far to look"
            value={reach}
            onValueChange={(value) =>
              void navigate({
                search: (previous) => ({
                  ...previous,
                  reach: value === 'all' ? undefined : value,
                }),
                replace: true,
              })
            }
            options={[
              { value: 'near', label: 'Next to it' },
              { value: 'all', label: 'Everything it feeds' },
            ]}
          />
        }
      />
      <div className="min-h-0 flex-1 overflow-y-auto lg:grid lg:grid-cols-[minmax(0,1fr)_300px] lg:overflow-hidden">
        <div className="flex min-w-0 flex-col gap-5 p-4 lg:overflow-y-auto lg:px-8 lg:py-7">
          <PageTitle
            title={
              map.depends
                ? `${counted(map.depends, 'thing')} ${are(map.depends, 'depends', 'depend')} on ${tableName(centre)}`
                : `Nothing is built from ${tableName(centre)}`
            }
          >
            {map.depends > 5
              ? 'The most used come first. The rest are grouped.'
              : 'Pick a table to see more about it.'}
          </PageTitle>
          <TablePicker
            env={env}
            placeholder={`Centre on another of ${counted(map.total, 'table')}`}
            onPick={goTo}
          />
          <MapDrawing
            map={map}
            everything={everything}
            picked={picked}
            zone={zone}
            onPick={setPicked}
          />
          {map.more_back || back > 1 ? (
            <div className="flex gap-4">
              {map.more_back ? (
                <Button
                  variant="link"
                  onClick={() =>
                    void navigate({
                      search: (previous) => ({ ...previous, back: back + 1 }),
                      replace: true,
                      resetScroll: false,
                    })
                  }
                >
                  Go back another step
                </Button>
              ) : null}
              {back > 1 ? (
                <Button
                  variant="link"
                  onClick={() =>
                    void navigate({
                      search: (previous) => ({ ...previous, back: undefined }),
                      replace: true,
                      resetScroll: false,
                    })
                  }
                >
                  Only one step back
                </Button>
              ) : null}
            </div>
          ) : null}
        </div>
        <aside
          aria-label="What you picked"
          className="flex flex-col gap-6 border-t border-line p-4 lg:overflow-y-auto lg:border-t-0 lg:border-l lg:px-[22px] lg:py-[26px]"
        >
          {node ? (
            <Picked
              node={node}
              env={env}
              zone={zone}
              now={map.observed_at}
              centre={centre}
              onCentre={goTo}
            />
          ) : null}
          <IfItBroke map={map} />
        </aside>
      </div>
    </>
  )
}

function Picked({
  node,
  ...props
}: {
  node: MapNode
  env: Env
  zone: string
  now: string
  centre: string
  onCentre: (asset: string) => void
}) {
  return node.kind === 'table' ? (
    <PickedTable table={node.table} {...props} />
  ) : (
    <PickedGroup group={node.group} onCentre={props.onCentre} />
  )
}

function PickedTable({
  table,
  env,
  zone,
  now,
  centre,
  onCentre,
}: {
  table: MapTable
  env: Env
  zone: string
  now: string
  centre: string
  onCentre: (asset: string) => void
}) {
  const id = table.asset_id
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <h2 className="m-0 font-mono text-sm font-medium [overflow-wrap:anywhere]">
          {tableName(id)}
        </h2>
        <p className="m-0 text-[13px] leading-normal text-text-3">
          {table.inside
            ? (table.description ?? 'Nobody has said what this is yet.')
            : 'Data from outside the lakehouse.'}
        </p>
      </div>
      {table.state ? (
        <dl className="m-0 grid grid-cols-[84px_minmax(0,1fr)] gap-y-2.5 text-[13px]">
          <dt className="text-muted-foreground">Updated</dt>
          <dd className="m-0">
            {updatedWords({ ...table, state: table.state }, zone, now)}
          </dd>
          <dt className="text-muted-foreground">Team</dt>
          <dd className="m-0">{teamName(table.team)}</dd>
          <dt className="text-muted-foreground">Used</dt>
          <dd className="m-0">
            {counted(table.uses, 'time')} in the last 7 days
          </dd>
        </dl>
      ) : null}
      <div className="flex flex-col items-start gap-2.5">
        {id === centre ? null : (
          <Button variant="outline" onClick={() => onCentre(id)}>
            Centre the map on it
          </Button>
        )}
        {table.inside ? (
          <>
            <Link
              to="/assets/$assetId"
              params={{ assetId: id }}
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Open it
            </Link>
            <Link
              to="/assets/$assetId"
              params={{ assetId: id }}
              search={{ env, dialog: 'materialize' }}
              className={buttonVariants({ variant: 'outline' })}
            >
              <PlayIcon /> Run it and what it feeds
            </Link>
          </>
        ) : null}
      </div>
    </>
  )
}

function PickedGroup({
  group,
  onCentre,
}: {
  group: MapGroup
  onCentre: (asset: string) => void
}) {
  const more = group.count - group.names.length
  return (
    <div className="flex min-h-0 flex-col gap-3">
      <h2 className="m-0 text-sm font-medium">{groupName(group)}</h2>
      <ul className="m-0 flex max-h-[420px] list-none flex-col overflow-y-auto p-0">
        {group.names.map((name) => (
          <li
            key={name}
            className="border-b border-line-soft py-2 text-[13px] last:border-0"
          >
            {group.kind === 'reports' ? (
              name
            ) : (
              <button
                type="button"
                title={name}
                onClick={() => onCentre(name)}
                className="block max-w-full cursor-pointer truncate font-mono text-xs text-link hover:underline"
              >
                {tableName(name)}
              </button>
            )}
          </li>
        ))}
      </ul>
      {more > 0 ? (
        <p className="m-0 text-[12.5px] text-muted-foreground">
          And {number(more)} more.
        </p>
      ) : null}
    </div>
  )
}

function IfItBroke({ map }: { map: TableMap }) {
  const name = tableName(map.centre.asset_id)
  const first = map.first_to_notice
  return (
    <section className="flex flex-col gap-2">
      <h2 className="m-0 text-sm font-medium">If {name} broke</h2>
      <p className="m-0 text-[13px] leading-normal text-text-3">
        {first
          ? `${map.teams.length === 1 ? `${teamName(map.teams[0] ?? '')} would` : `${number(map.teams.length)} teams would`} see old numbers. ${
              first.uses
                ? `The first to notice would be ${teamName(first.team)}, in ${tableName(first.asset_id)}.`
                : ''
            }`
          : 'Nothing else would go stale, because nothing is built from it.'}
      </p>
    </section>
  )
}
