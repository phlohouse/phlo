/** What stands beside a page. On a small screen it goes above or below it. */
import { cn } from '@/lib/utils'
import { Heading } from '@/components/ui/heading'
import type * as React from 'react'

type SideProps = React.ComponentProps<'aside'> & {
  /** The width from which it stands beside the page: of the screen, or of the pane it is in. */
  from?: 'lg' | 'xl' | 'pane'
}

const right = {
  pane: '@4xl:border-t-0 @4xl:border-l @4xl:px-4',
  lg: 'lg:overflow-y-auto lg:border-t-0 lg:border-l lg:px-4',
  xl: 'xl:w-[340px] xl:overflow-y-auto xl:border-t-0 xl:border-l xl:px-4',
}

/** On the right: more about the page, or about what was picked in it. */
export function SidePanel({ from = 'lg', className, ...props }: SideProps) {
  return (
    <aside
      className={cn(
        'flex min-w-0 shrink-0 flex-col gap-4 border-t border-line px-3 py-3 text-[13px]',
        right[from],
        className,
      )}
      {...props}
    />
  )
}

/** One subject in the panel on the right. */
export function SideSection({
  title,
  children,
}: {
  title: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <section className="flex min-w-0 flex-col gap-2.5">
      <Heading level={3}>{title}</Heading>
      {children}
    </section>
  )
}

/** On the left: what there is to pick from. */
export function SideList({
  hides = false,
  className,
  ...props
}: React.ComponentProps<'aside'> & {
  /** A small screen opens it another way. */
  hides?: boolean
}) {
  return (
    <aside
      className={cn(
        'min-w-0 shrink-0 border-line p-2 lg:w-[240px] lg:overflow-y-auto lg:border-r lg:border-b-0',
        hides ? 'hidden lg:block' : 'w-full border-b',
        className,
      )}
      {...props}
    />
  )
}
