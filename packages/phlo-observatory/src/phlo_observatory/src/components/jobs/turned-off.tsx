/** What is turned off, below the jobs that would have run it. */
import { Link } from '@tanstack/react-router'
import { getTables } from '@/lib/data/api/tables'
import { useRead } from '@/lib/use-read'
import { number, tableName } from '@/lib/words'
import { TurnOn } from '@/components/assets/turned-off'
import { Line, Lines, ListStrip } from '@/components/ui/split'
import type { Env } from '@/lib/data/types'

/** `seen` is when the page was read, so that this is read again with it. */
export function TurnedOff({ env, seen }: { env: Env; seen: string }) {
  const { value } = useRead(['turned-off', env, seen], () =>
    getTables({ data: { env, state: 'off', sort: 'name', limit: 500 } }),
  )
  if (!value?.items.length) return null
  return (
    <>
      <ListStrip title={`Turned off, ${number(value.items.length)}`}>
        {value.items.length > 1 ? (
          <TurnOn
            env={env}
            what={{ asset_ids: value.items.map((item) => item.asset_id) }}
            name={`all ${number(value.items.length)}`}
            label="Turn all on"
          />
        ) : null}
      </ListStrip>
      <Lines label="Turned off" lined>
        {value.items.map(({ asset_id: id, kind }) => (
          <Line
            key={id}
            aside={
              <TurnOn
                env={env}
                what={{ asset_ids: [id] }}
                name={tableName(id)}
                file={kind === 'file'}
              />
            }
          >
            <Link
              to="/assets/$assetId"
              params={{ assetId: id }}
              search={{ env }}
              title={id}
              className="font-mono text-[12.5px]"
            >
              {tableName(id)}
            </Link>
          </Line>
        ))}
      </Lines>
    </>
  )
}
