/** Facts with a name each, such as who owns a table and when it was updated. */
import * as React from 'react'
import { cn } from '@/lib/utils'

export type Fact = readonly [name: React.ReactNode, value: React.ReactNode]

/** One fact a line, with the names in a column of their own. */
export function Facts({
  items,
  keyWidth = 110,
  className,
}: {
  items: ReadonlyArray<Fact>
  keyWidth?: number
  className?: string
}) {
  return (
    <dl
      className={cn('m-0 grid gap-x-3 gap-y-1 text-[13px]', className)}
      style={{ gridTemplateColumns: `${keyWidth}px minmax(0,1fr)` }}
    >
      {items.map(([name, value], index) => (
        <React.Fragment key={index}>
          <dt className="text-muted-foreground">{name}</dt>
          <dd className="m-0 min-w-0 text-foreground [overflow-wrap:anywhere]">
            {value}
          </dd>
        </React.Fragment>
      ))}
    </dl>
  )
}

/** Next to each other, with the name above its value. Say how many go in a row with a grid class. */
export function FactGrid({
  items,
  className,
}: {
  items: ReadonlyArray<Fact>
  className?: string
}) {
  return (
    <dl className={cn('m-0 grid gap-x-5 gap-y-2 text-[13px]', className)}>
      {items.map(([name, value], index) => (
        <div key={index} className="min-w-0">
          <dt className="text-[12.5px] text-muted-foreground">{name}</dt>
          <dd className="m-0 [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

/** The few facts that matter most, across the top of a pane with a line between them. */
export function FactStrip({ items }: { items: ReadonlyArray<Fact> }) {
  return (
    <dl className="m-0 grid shrink-0 grid-cols-2 border-b border-line text-[13px] @xl:auto-cols-fr @xl:grid-flow-col @xl:grid-cols-none">
      {items.map(([name, value], index) => (
        <div
          key={index}
          className="min-w-0 border-line px-3 py-1.5 not-first:border-l @max-xl:odd:border-l-0 @max-xl:last:odd:col-span-2 @max-xl:[&:nth-child(n+3)]:border-t"
        >
          <dt className="text-[12px] text-muted-foreground">{name}</dt>
          <dd className="m-0 font-medium [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  )
}
