/** Which domain tables belong to, as headings that fold in every list of tables. */
import * as React from 'react'
import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react'
import { inOrder } from '@/lib/domains'
import { counted, number } from '@/lib/words'
import { Button } from '@/components/ui/button'
import type { Group } from '@/components/ui/table'

export function DomainHeading({
  name,
  count,
  noun = 'table',
  behind = 0,
  open,
  onToggle,
}: {
  name: string
  count: number
  noun?: string
  behind?: number
  open: boolean
  onToggle: () => void
}) {
  const Chevron = open ? ChevronDownIcon : ChevronRightIcon
  return (
    <Button
      variant="bare"
      aria-expanded={open}
      onClick={onToggle}
      className="w-full gap-1.5 text-xs text-muted-foreground"
    >
      <Chevron aria-hidden className="size-3 shrink-0 text-faint" />
      <span className="truncate text-[12.5px] font-medium text-foreground">
        {name}
      </span>
      <span className="shrink-0 tabular-nums">{counted(count, noun)}</span>
      {behind ? (
        <span className="ml-auto shrink-0 text-bad-text tabular-nums">
          {number(behind)} behind
        </span>
      ) : null}
    </Button>
  )
}

/** With more rows than this, only the first domain is open to begin with. */
const FEW = 100

/** Rows under a heading for each domain. Rows of one domain only need no heading. */
export function useDomains<TRow>(
  rows: ReadonlyArray<TRow>,
  domainOf: (row: TRow) => string,
  {
    noun,
    isBehind,
    first = rows.length,
  }: {
    noun?: string
    isBehind?: (row: TRow) => boolean
    /** How many of the rows to show. The headings still count all of them. */
    first?: number
  } = {},
): { rows: ReadonlyArray<TRow>; groups: Array<Group<TRow>> } {
  const [turned, setTurned] = React.useState<ReadonlySet<string>>(new Set())
  const names = inOrder(new Set(rows.map(domainOf)))
  if (names.length < 2)
    return { rows, groups: [{ key: 'rows', rows: rows.slice(0, first) }] }
  const parts = names.map((name) => ({
    name,
    own: rows.filter((row) => domainOf(row) === name),
  }))
  let left = first
  const groups = parts.flatMap(({ name, own }, at) => {
    const shown = own.slice(0, left)
    if (!left) return []
    left -= shown.length
    const open = (rows.length <= FEW || at === 0) !== turned.has(name)
    return {
      key: name,
      rows: open ? shown : [],
      title: (
        <DomainHeading
          name={name}
          count={own.length}
          noun={noun}
          behind={isBehind ? own.filter(isBehind).length : 0}
          open={open}
          onToggle={() =>
            setTurned((before) => {
              const after = new Set(before)
              if (!after.delete(name)) after.add(name)
              return after
            })
          }
        />
      ),
    }
  })
  return { rows: parts.flatMap(({ own }) => own), groups }
}
