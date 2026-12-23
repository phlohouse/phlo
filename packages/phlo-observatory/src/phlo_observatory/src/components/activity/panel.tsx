/** The bordered panel, and the title above what a page is about. */
import { cn } from '@/lib/utils'
import { Heading } from '@/components/ui/heading'
import type * as React from 'react'

export function Panel({
  className,
  ...props
}: React.ComponentProps<'section'>) {
  return (
    <section
      className={cn('rounded-xl border border-border-card bg-card', className)}
      {...props}
    />
  )
}

export function PageTitle({
  title,
  children,
}: {
  title: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Heading level={2} size="page">
        {title}
      </Heading>
      {children ? (
        <p className="m-0 max-w-[90ch] text-[13px] leading-normal text-text-2">
          {children}
        </p>
      ) : null}
    </div>
  )
}
