/** Lists changes to models: what each is for, who wrote it and how far it is. */
import { Link } from '@tanstack/react-router'
import { changeTitle, nowWords, tableOf } from '@/lib/changes'
import { moment, useTimeZone } from '@/lib/time'
import { listed } from '@/lib/words'
import { Badge } from '@/components/ui/badge'
import { DataTable, rowLinkClass } from '@/components/ui/table'
import type { ChangeSummary } from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'
import type * as React from 'react'

export function ChangeTable({
  env,
  changes,
  empty,
}: {
  env: Env
  changes: Array<ChangeSummary>
  empty: React.ReactNode
}) {
  const zone = useTimeZone()
  const now = Date.now()
  return (
    <DataTable
      label="Changes"
      frameless
      stacks
      rows={changes}
      rowKey={(change) => change.id}
      empty={empty}
      columns={[
        {
          key: 'what',
          head: 'Change',
          phone: 'line',
          heads: true,
          title: changeTitle,
          cell: (change) => (
            <Link
              to="/changes/$changeId"
              params={{ changeId: change.id }}
              search={{ env }}
              className={rowLinkClass}
            >
              {changeTitle(change)}
            </Link>
          ),
        },
        {
          key: 'model',
          head: 'Models',
          kind: 'code',
          width: '22%',
          title: (change) => change.models.map(({ model }) => model).join(', '),
          cell: (change) =>
            listed(change.models.map(({ model }) => tableOf(model))),
        },
        {
          key: 'by',
          head: 'Who',
          width: '120px',
          title: (change) => change.by,
          cell: (change) => (change.mine ? 'You' : change.by),
        },
        {
          key: 'at',
          head: 'Touched last',
          width: '120px',
          cell: (change) => moment(change.updated_at, zone, now),
        },
        {
          key: 'state',
          head: 'Now',
          width: '170px',
          cell: (change) => {
            const { tone, words } = nowWords(change)
            return <Badge variant={tone}>{words}</Badge>
          },
        },
      ]}
    />
  )
}
