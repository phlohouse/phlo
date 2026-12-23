/** The way to the page that shows a row that stopped a load, and helps to fix it. */
import { Link } from '@tanstack/react-router'
import { buttonVariants } from '@/components/ui/button'
import { tableName } from '@/lib/words'
import type { FailureReason } from '@/lib/data/api/activity'
import type { Env } from '@/lib/data/types'

/** The name its files go by: without what the package that loads it puts in front. */
export const fileTableName = (asset: string) =>
  tableName(asset).replace(/^[^_]+_/, '')

export function FixRowLink({
  env,
  kind,
  asset,
  first = true,
}: {
  env: Env
  kind: FailureReason['kind'] | undefined
  asset: string | undefined
  first?: boolean
}) {
  if (kind !== 'row' || !asset) return null
  return (
    <Link
      to="/file-tables/$table/fix"
      params={{ table: fileTableName(asset) }}
      search={{ env }}
      className={buttonVariants({ variant: first ? 'default' : 'outline' })}
    >
      See the row and fix it
    </Link>
  )
}
