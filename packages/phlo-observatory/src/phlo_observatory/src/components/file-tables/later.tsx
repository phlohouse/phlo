/** Shows a page while some of its answers are still being read. */
import * as React from 'react'
import { Await } from '@tanstack/react-router'
import { errorWords } from '@/lib/words'
import { Skeleton } from '@/components/ui/separator'

/** Read behind the rest of the page; an answer, or why there is none. */
export type Later<T> = Promise<
  { value: T; error: null } | { value: null; error: string }
>

export const later = <T,>(request: Promise<T>): Later<T> =>
  request.then(
    (value) => ({ value, error: null }),
    (error: unknown) => ({ value: null, error: errorWords(error) }),
  )

export function Ready<T>({
  from,
  lines,
  children,
}: {
  from: Later<T>
  lines: number
  children: (answer: Awaited<Later<T>>) => React.ReactNode
}) {
  const waiting = (
    <div
      role="status"
      aria-label="Loading"
      className="flex flex-col gap-3 py-2"
    >
      {Array.from({ length: lines }).map((_, index) => (
        <Skeleton key={index} className="h-4 w-full" />
      ))}
    </div>
  )
  return (
    <React.Suspense fallback={waiting}>
      <Await promise={from}>{children}</Await>
    </React.Suspense>
  )
}
