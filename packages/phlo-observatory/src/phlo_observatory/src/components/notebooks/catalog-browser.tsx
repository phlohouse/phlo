/** The tables a notebook's SQL cells can read. Picking one adds a cell that reads it. */
import * as React from 'react'
import { getReadable } from '@/lib/data/api/catalog'
import { pickTables } from '@/lib/pick-tables'
import { errorWords } from '@/lib/words'
import { TableTree } from '@/components/tables/table-tree'
import { Button } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import type { PickTable } from '@/lib/pick-tables'

type Read = { tables: Array<PickTable>; truncated: boolean }

export function CatalogBrowser({
  env,
  blocked,
  onQuery,
}: {
  env: string
  /** Why no cell can be added. */
  blocked?: string
  onQuery: (table: PickTable) => void
}) {
  const [read, setRead] = React.useState<Read | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [again, setAgain] = React.useState(0)
  React.useEffect(() => {
    let wanted = true
    setError(null)
    getReadable({ data: { env } }).then(
      (found) =>
        wanted &&
        setRead({ tables: pickTables(found), truncated: found.truncated }),
      (reason) => wanted && setError(errorWords(reason)),
    )
    return () => {
      wanted = false
    }
  }, [env, again])
  if (error)
    return (
      <div className="flex flex-col items-start gap-2 px-2">
        <Said tone="bad">{error}</Said>
        <Button variant="outline" onClick={() => setAgain((n) => n + 1)}>
          Try again
        </Button>
      </div>
    )
  if (!read) return <Said className="px-2">Reading the tables…</Said>
  return (
    <TableTree
      env={env}
      {...read}
      act={{ label: 'Read it in a new cell', blocked, run: onQuery }}
    />
  )
}
