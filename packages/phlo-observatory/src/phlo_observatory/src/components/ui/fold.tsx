/** Something most people can skip, folded behind its title. */
import { ChevronRightIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type * as React from 'react'

export function Fold({
  title,
  framed = false,
  className,
  children,
  ...props
}: Omit<React.ComponentProps<'details'>, 'title'> & {
  title: React.ReactNode
  framed?: boolean
}) {
  return (
    <details
      className={cn(
        'group/fold min-w-0 text-[13px]',
        framed && 'rounded-xl border border-border-card px-4 py-2.5',
        className,
      )}
      {...props}
    >
      <summary className="flex min-h-7 cursor-pointer list-none items-center gap-2 rounded text-text-2 outline-none hover:text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring [&::-webkit-details-marker]:hidden">
        <ChevronRightIcon
          aria-hidden
          className="size-3 shrink-0 text-faint transition-transform group-open/fold:rotate-90"
        />
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{title}</span>
      </summary>
      <div className="pt-2">{children}</div>
    </details>
  )
}
