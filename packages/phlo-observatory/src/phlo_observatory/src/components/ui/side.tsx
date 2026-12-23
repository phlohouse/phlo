/** What stands beside a page. On a small screen it goes above or below it. */
import { cn } from '@/lib/utils'
import { Heading } from '@/components/ui/heading'
import type * as React from 'react'

type SideProps = React.ComponentProps<'aside'> & {
  /** The screen width from which it stands beside the page. */
  from?: 'lg' | 'xl'
}

const right = {
  lg: 'lg:overflow-y-auto lg:border-t-0 lg:border-l lg:px-[22px]',
  xl: 'xl:w-[340px] xl:overflow-y-auto xl:border-t-0 xl:border-l xl:px-[22px]',
}

/** On the right: more about the page, or about what was picked in it. */
export function SidePanel({ from = 'lg', className, ...props }: SideProps) {
  return (
    <aside
      className={cn(
        'flex min-w-0 shrink-0 flex-col gap-6 border-t border-line px-4 py-6 text-[13px]',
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
        'min-w-0 shrink-0 border-line p-2.5 lg:w-[260px] lg:overflow-y-auto lg:border-r lg:border-b-0',
        hides ? 'hidden lg:block' : 'w-full border-b',
        className,
      )}
      {...props}
    />
  )
}
