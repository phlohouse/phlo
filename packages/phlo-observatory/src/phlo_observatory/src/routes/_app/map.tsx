/** The map: what one table is built from, what uses it, and who would notice if it broke. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { PlayIcon } from 'lucide-react'
import { z } from 'zod'
import { WhatItIs } from '@/components/assets/said'
import { getMapPage } from '@/lib/data/api/tables'
import { mapColumns } from '@/lib/map-layout'
import { updatedWords } from '@/lib/table-words'
import { NO_DOMAIN } from '@/lib/domains'
import { useTimeZone } from '@/lib/time'
import { useRefresh } from '@/lib/use-refresh'
import { are, counted, number, tableName } from '@/lib/words'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { MapDrawing, groupName } from '@/components/tables/map'
import { TablePicker } from '@/components/tables/table-picker'
import { Button, buttonVariants } from '@/components/ui/button'
import { Segmented } from '@/components/ui/toggle-group'
import { SidePanel } from '@/components/ui/side'
import { Said } from '@/components/ui/notice'
import {
  Block,
  Line,
  Lines,
  ListStrip,
  PickHeader,
} from '@/components/ui/split'
import { Heading } from '@/components/ui/heading'
import { Facts } from '@/components/ui/facts'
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
  loader: ({ deps }) => getMapPage({ data: deps }),
  head: () => ({ meta: [{ title: 'Map · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: MapPage,
})

function MapPage() {
  const map = Route.useLoaderData()
  return map ? <Drawn map={map} /> : <NoTables />
}

function NoTables() {
  const { env } = Route.useSearch()
  return (
    <>
      <PageHeader title="Map" />
      <PageBody>
        <EmptyState
          title="There are no tables yet"
          action={
            <Link to="/sources" search={{ env, tab: 'add' }}>
              Add a source
            </Link>
          }
        >
          The map shows what each table is built from and what uses it. It
          starts with the first table your project loads.
        </EmptyState>
      </PageBody>
    </>
  )
}

function Drawn({ map }: { map: TableMap }) {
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
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto @two/page:flex-row @two/page:overflow-hidden">
        <div className="flex min-w-0 flex-col gap-3 px-3 py-2 @two/page:flex-1 @two/page:overflow-y-auto">
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <Heading level={2} className="mr-auto">
              {map.depends
                ? `${counted(map.depends, 'thing')} ${are(map.depends, 'depends', 'depend')} on ${tableName(centre)}`
                : `Nothing is built from ${tableName(centre)}`}
              {map.depends > 5 ? (
                <span className="ml-2 text-[12.5px] font-normal text-muted-foreground">
                  the most used come first
                </span>
              ) : null}
            </Heading>
            <TablePicker
              env={env}
              placeholder={`Centre on another of ${counted(map.total, 'table')}`}
              onPick={goTo}
            />
          </div>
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
        <SidePanel
          name="map"
          aria-label="What you picked"
          className="gap-0 p-0 @two/page:px-0"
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
        </SidePanel>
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
  const updated = table.state
    ? updatedWords({ ...table, state: table.state }, zone, now)
    : ''
  return (
    <>
      <PickHeader
        title={tableName(id)}
        code
        actions={
          table.inside ? (
            <>
              <Link
                to="/assets/$assetId"
                params={{ assetId: id }}
                search={{ env }}
                className={buttonVariants({ variant: 'outline' })}
              >
                Open
              </Link>
              {table.state === 'off' ? null : (
                <Link
                  to="/assets/$assetId"
                  params={{ assetId: id }}
                  search={{ env, dialog: 'materialize' }}
                  title={
                    table.kind === 'file'
                      ? 'Write it again'
                      : 'Run it and what it feeds'
                  }
                  className={buttonVariants({ variant: 'outline' })}
                >
                  <PlayIcon /> Run
                </Link>
              )}
            </>
          ) : null
        }
      >
        {table.inside ? (
          <WhatItIs env={env} table={id} text={table.description} />
        ) : (
          'Data from outside the lakehouse.'
        )}
      </PickHeader>
      {table.state || id !== centre ? (
        <Block
          title="About it"
          aside={
            id === centre ? null : (
              <Button variant="link" onClick={() => onCentre(id)}>
                Centre the map on it
              </Button>
            )
          }
        >
          {table.state ? (
            <Facts
              keyWidth={72}
              items={
                table.kind === 'file'
                  ? [
                      ['What', 'A file that is written from the tables'],
                      ['Written', updated],
                    ]
                  : [
                      ['Updated', updated],
                      ['Domain', table.domain],
                      [
                        'Used',
                        <>{counted(table.uses, 'time')} in the last 7 days</>,
                      ],
                    ]
              }
            />
          ) : null}
        </Block>
      ) : null}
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
    <>
      <ListStrip title={groupName(group)}>{number(group.count)}</ListStrip>
      <Lines label={groupName(group)} lined>
        {group.names.map((name) => (
          <Line key={name}>
            {group.kind === 'reports' ? (
              name
            ) : (
              <Button
                variant="link"
                title={name}
                onClick={() => onCentre(name)}
                className="block max-w-full truncate font-mono text-[12.5px]"
              >
                {tableName(name)}
              </Button>
            )}
          </Line>
        ))}
      </Lines>
      {more > 0 ? (
        <Said className="px-3 py-1.5">And {number(more)} more.</Said>
      ) : null}
    </>
  )
}

const tablesIn = (domain: string) =>
  domain === NO_DOMAIN ? 'Tables' : `Tables in ${domain}`

function IfItBroke({ map }: { map: TableMap }) {
  const name = tableName(map.centre.asset_id)
  const first = map.first_to_notice
  const files = map.files
    ? `${counted(map.files, 'exported file')} would ${first ? 'also ' : ''}not be written.`
    : ''
  return (
    <Block title={`If ${name} broke`}>
      <Said>
        {map.centre.kind === 'file'
          ? 'Whoever uses the file would keep the last one.'
          : first
            ? `${map.domains.length === 1 ? tablesIn(map.domains[0]) : `Tables in ${counted(map.domains.length, 'domain')}`} would show old numbers. ${
                first.uses
                  ? `People would notice it first in ${tableName(first.asset_id)}${map.domains.length > 1 ? `, in ${first.domain}` : ''}.`
                  : ''
              } ${files}`
            : files ||
              'Nothing else would go stale, because nothing is built from it.'}
      </Said>
    </Block>
  )
}
