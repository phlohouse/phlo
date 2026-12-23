/** The bordered panels that Home and the runs pages are made of. */
import { Link } from '@tanstack/react-router'
import { ChevronRightIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Heading } from '@/components/ui/heading'
import type * as React from 'react'
import type { Env } from '@/lib/data/types'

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

/** A small panel with one fact in it, that opens the page behind the fact. */
export function FactPanel({
  label,
  to,
  env,
  fact,
  children,
}: {
  label: string
  to?: '/assets' | '/runs' | '/services' | '/pipelines'
  env: Env
  fact: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <Panel className="flex min-w-0 flex-col gap-1.5 p-4">
      <Heading level={2} size="label">
        {to ? (
          <Link
            to={to}
            search={{ env }}
            className="flex items-center justify-between gap-2 text-muted-foreground hover:text-foreground"
          >
            {label}
            <ChevronRightIcon className="size-3.5" aria-hidden />
          </Link>
        ) : (
          label
        )}
      </Heading>
      <div className="text-[13px] font-medium break-words">{fact}</div>
      {children}
    </Panel>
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
