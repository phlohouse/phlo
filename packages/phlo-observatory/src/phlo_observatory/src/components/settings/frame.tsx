/** Frames a settings page: its header, and the page below it. */
import { cn } from '@/lib/utils'
import type * as React from 'react'

export function SettingsFrame({
  header,
  children,
  className,
}: {
  header: React.ReactNode
  children: React.ReactNode
  className?: string
}) {
  return (
    <>
      {header}
      <div className={cn('flex min-h-0 min-w-0 flex-1 flex-col', className)}>
        {children}
      </div>
    </>
  )
}
