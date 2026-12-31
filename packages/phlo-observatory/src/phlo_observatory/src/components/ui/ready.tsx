/** Shows an answer once it is there, and says so when there is none. */
import { Said } from '@/components/ui/notice'
import { Skeleton } from '@/components/ui/separator'
import type * as React from 'react'

/** What was asked for: the answer, or why there is none. */
export type Read<T> = {
  value: T | null
  error: string | null
  /** There is no answer yet. */
  pending: boolean
  /** The last look got no answer. What an earlier one brought is still there. */
  failing: boolean
}

/**
 * An answer once it is there, and until then a few grey lines, or why there is none.
 * The course's browser check calls a page with `data-check="unread"` on it broken.
 */
export function Ready<T>({
  read,
  lines = 3,
  children,
}: {
  read: Read<T>
  lines?: number
  children: (value: T) => React.ReactNode
}) {
  if (read.value !== null) return children(read.value)
  if (read.error) return <Said data-check="unread">{read.error}</Said>
  if (!read.pending) return null
  return (
    <div
      role="status"
      aria-label="Loading"
      className="flex flex-col gap-2 py-1"
    >
      {Array.from({ length: lines }, (_, index) => (
        <Skeleton key={index} className="h-3.5 w-full" />
      ))}
    </div>
  )
}
