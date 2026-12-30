/** Expands real table changes into schema differences pinned to observed branch heads. */
import * as React from 'react'
import { getBranchSchemaDiff } from '@/lib/data/api/branches'
import { Button } from '@/components/ui/button'
import { DataTable } from '@/components/ui/table'
import { Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { useCan } from '@/lib/capability-pages'
import { counted } from '@/lib/words'
import type {
  BranchDiff,
  BranchSchemaComparison,
} from '@/lib/data/api/branches'

const changes = { added: 'New', modified: 'Changed', deleted: 'Gone' }

function TableChange({
  env,
  diff,
  change,
}: {
  env: string
  diff: BranchDiff
  change: BranchDiff['items'][number]
}) {
  const canCompare = useCan('branches')('compare_columns')
  const [schema, setSchema] = React.useState<BranchSchemaComparison>()
  const [error, setError] = React.useState<string>()
  const [pending, setPending] = React.useState(false)
  async function load() {
    setPending(true)
    setError(undefined)
    try {
      setSchema(
        await getBranchSchemaDiff({
          data: {
            env,
            branch: diff.source,
            target: diff.target,
            tableKey: change.key,
            sourceHash: diff.source_hash,
            targetHash: diff.target_hash,
          },
        }),
      )
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : 'The columns could not be read.',
      )
    } finally {
      setPending(false)
    }
  }
  return (
    <li className="flex flex-col gap-1.5 border-t border-line-soft px-3 py-1.5 first:border-t-0">
      <span className="flex min-w-0 items-center gap-2">
        <span
          className="min-w-0 flex-1 truncate font-mono text-[12.5px]"
          title={change.key}
        >
          {change.key}
        </span>
        <span className="text-muted-foreground">{changes[change.status]}</span>
        {canCompare ? (
          <Button variant="link" disabled={pending} onClick={() => void load()}>
            {pending ? 'Reading…' : schema ? 'Read again' : 'Its columns'}
          </Button>
        ) : null}
      </span>
      {schema ? (
        <DataTable
          label={`Columns of ${change.key} that change`}
          rows={schema.columns}
          rowKey={(column) => column.name}
          empty="Its columns stay the same. Only its rows change."
          columns={[
            {
              key: 'target',
              head: `On ${diff.target}`,
              kind: 'code',
              className: 'bg-bad-soft text-bad-text',
              cell: (column) =>
                column.target
                  ? `- ${column.target.name} ${column.target.type}`
                  : 'Not there',
            },
            {
              key: 'source',
              head: `On ${diff.source}`,
              kind: 'code',
              className: 'bg-ok-wash text-ok-text',
              cell: (column) =>
                column.source
                  ? `+ ${column.source.name} ${column.source.type}`
                  : 'Not there',
            },
          ]}
        />
      ) : null}
      {error ? <Said tone="bad">{error}</Said> : null}
    </li>
  )
}

export function BranchTableChanges({
  env,
  diff,
}: {
  env: string
  diff: BranchDiff
}) {
  return (
    <Block
      title="Tables that change"
      aside={
        diff.truncated
          ? 'The first 500'
          : diff.items.length
            ? counted(diff.items.length, 'table')
            : undefined
      }
      flush={diff.items.length > 0}
    >
      {diff.items.length ? (
        <ul className="m-0 list-none p-0">
          {diff.items.map((change) => (
            <TableChange
              key={`${change.key}:${diff.source_hash}:${diff.target_hash}`}
              env={env}
              diff={diff}
              change={change}
            />
          ))}
        </ul>
      ) : (
        <Said>Nothing that {diff.target} does not have.</Said>
      )}
    </Block>
  )
}
