/** Draws what a table is built from and what uses it, one step to each side. */
import { Link, useNavigate } from '@tanstack/react-router'
import { Heading } from '@/components/ui/heading'
import { useTimeZone } from '@/lib/time'
import { exportWords } from '@/lib/exported'
import { are, counted } from '@/lib/words'
import { MapDrawing } from '@/components/tables/map'
import type { ApiAssetDetail } from '@/lib/data/api/assets'
import type { TableMap } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

export function WhereFromTab({
  asset,
  map,
  env,
}: {
  asset: ApiAssetDetail
  map: TableMap
  env: Env
}) {
  const zone = useTimeZone()
  const navigate = useNavigate()
  const inside = new Set(
    [...map.built_from, map.direct]
      .flatMap((column) => column.tables)
      .filter((table) => table.inside)
      .map((table) => table.asset_id),
  )
  const reports = asset.reports ?? []
  return (
    <div className="flex flex-col gap-4 px-3 py-3 @two/page:p-4">
      <p className="m-0 text-[13px] text-text-2">
        {asset.exported
          ? `${exportWords(asset.exported)} `
          : map.built_from.length
            ? ''
            : asset.source_name
              ? `It is loaded straight from its source, ${asset.source_name}. `
              : 'It isn’t built from another table. '}
        {map.depends
          ? `${counted(map.depends, 'thing')} ${are(map.depends, 'depends', 'depend')} on it.`
          : asset.exported
            ? ''
            : 'Nothing depends on it yet.'}{' '}
        <Link to="/map" search={{ env, table: asset.id }}>
          Open the map
        </Link>
      </p>
      <MapDrawing
        map={map}
        everything={false}
        picked={asset.id}
        zone={zone}
        onPick={(id) => {
          if (id === asset.id) return
          void (inside.has(id)
            ? navigate({
                to: '/assets/$assetId',
                params: { assetId: id },
                search: { env, tab: 'lineage' },
              })
            : navigate({ to: '/map', search: { env, table: asset.id } }))
        }}
      />
      {reports.length ? (
        <section className="flex flex-col gap-1.5">
          <Heading level={3} size="label">
            Reports made from it
          </Heading>
          <ul className="m-0 list-none p-0 text-[13px]">
            {reports.map((report) => (
              <li
                key={report}
                className="border-b border-line-soft py-2 last:border-0"
              >
                {report}
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  )
}
