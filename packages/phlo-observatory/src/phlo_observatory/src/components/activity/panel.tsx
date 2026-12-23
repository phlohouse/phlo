/** The bordered panels that Home and the runs pages are made of. */
import { Link } from '@tanstack/react-router'
import { ChevronRightIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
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
      <h2 className="m-0 text-[13px] font-normal text-muted-foreground">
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
      </h2>
      <div className="text-sm font-medium break-words">{fact}</div>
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
      <h2 className="m-0 text-lg leading-tight font-semibold tracking-[-0.01em] text-balance">
        {title}
      </h2>
      {children ? (
        <p className="m-0 max-w-[90ch] text-[13px] leading-normal text-text-2">
          {children}
        </p>
      ) : null}
    </div>
  )
}
