/** The parts of a list to pick from: a titled run of lines, and a group that opens. */
import * as React from 'react'
import { ChevronDownIcon, ChevronRightIcon } from 'lucide-react'
import { number } from '@/lib/words'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'

/** Nothing shows without a title. */
export function Listed({
  title,
  children,
}: {
  title: string | null
  children: React.ReactNode
}) {
  const id = React.useId()
  if (!title) return null
  return (
    <section aria-labelledby={id} className="min-w-0">
      <Heading id={id} level={2} size="label" className="px-2 pb-1">
        {title}
      </Heading>
      <ul className="m-0 list-none p-0">{children}</ul>
    </section>
  )
}

export function ListedGroup({
  title,
  count,
  open,
  onToggle,
  children,
}: {
  title: string
  count: number
  open: boolean
  onToggle: () => void
  children: React.ReactNode
}) {
  const Chevron = open ? ChevronDownIcon : ChevronRightIcon
  return (
    <li>
      <Button
        variant="item"
        aria-expanded={open}
        onClick={onToggle}
        className="min-h-7 gap-1.5 px-2 py-0"
      >
        <Chevron className="size-3 text-faint" />
        <span className="min-w-0 flex-1 truncate">{title}</span>
        <span className="text-[11.5px] text-muted-foreground">
          {number(count)}
        </span>
      </Button>
      {open ? <ul className="m-0 list-none p-0 pl-3">{children}</ul> : null}
    </li>
  )
}
