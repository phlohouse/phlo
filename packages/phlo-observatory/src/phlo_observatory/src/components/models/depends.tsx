/** What a change to a model could change further on. */
import { Link } from '@tanstack/react-router'
import { NO_DOMAIN } from '@/lib/domains'
import { are, counted, listed, tableName } from '@/lib/words'
import { SideSection } from '@/components/ui/side'
import type { TableMap } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

/** "2 other tables and 1 file" */
const whatElse = ({ depends, files }: TableMap) =>
  [
    depends > files ? counted(depends - files, 'other table') : '',
    files ? counted(files, 'file') : '',
  ]
    .filter(Boolean)
    .join(' and ')

export function Depends({
  env,
  asset,
  map,
}: {
  env: Env
  asset: string
  map: TableMap | null
}) {
  if (!map)
    return (
      <SideSection title="What is built from it">
        <p className="m-0 text-text-2">phlo knows once it has run.</p>
      </SideSection>
    )
  const domains = map.domains.filter((name) => name !== NO_DOMAIN)
  const used = [...map.direct.tables, ...map.further.tables]
    .sort((a, b) => b.uses - a.uses)
    .slice(0, 3)
    .map((table) => tableName(table.asset_id))
  return (
    <SideSection
      title={
        map.depends
          ? `This could change ${whatElse(map)}`
          : 'Nothing else is built from it'
      }
    >
      {map.depends ? (
        <p className="m-0 leading-normal text-text-2">
          {domains.length ? `In ${listed(domains)}. ` : ''}
          {used.length ? (
            <>
              {used.length < map.depends
                ? 'Such as'
                : are(used.length, 'It is', 'They are')}{' '}
              <span className="font-mono text-[12.5px] [overflow-wrap:anywhere]">
                {listed(used)}
              </span>
              .
            </>
          ) : null}
        </p>
      ) : null}
      <Link to="/map" search={{ env, table: asset }}>
        See it on the map
      </Link>
    </SideSection>
  )
}
