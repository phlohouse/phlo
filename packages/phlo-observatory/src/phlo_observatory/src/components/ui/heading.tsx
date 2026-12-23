/** Every heading of Observatory. The size says what it heads, and the level is for people who listen. */
import { cn } from '@/lib/utils'
import type * as React from 'react'

const sizes = {
  /** What the page is about. */
  page: 'text-lg leading-tight font-semibold tracking-[-0.01em]',
  /** A part of the page, a panel or a card. */
  section: 'text-sm font-medium',
  /** A part of a section. */
  small: 'text-[13px] font-medium',
  /** Names a short list or a fact, and stays in the background. */
  label: 'text-[12.5px] font-normal text-muted-foreground',
}

export function Heading({
  level = 2,
  size = 'section',
  code = false,
  className,
  ...props
}: React.ComponentProps<'h2'> & {
  level?: 1 | 2 | 3 | 4
  size?: keyof typeof sizes
  /** For the name of something in the code font, such as a table. */
  code?: boolean
}) {
  const Tag = `h${level}` as const
  return (
    <Tag
      className={cn(
        'm-0 [overflow-wrap:anywhere]',
        sizes[size],
        code && 'font-mono',
        className,
      )}
      {...props}
    />
  )
}
