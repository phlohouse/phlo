/** The shape of the pages that take someone from a file to a table they can trust. */
import { CheckIcon, XIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import type * as React from 'react'

const steps = 4

/** "Step 2 of 4", with a bar for each. */
export function StepOf({ step }: { step: number }) {
  return (
    <span className="flex items-center gap-2.5 text-[12.5px] text-muted-foreground">
      Step {step} of {steps}
      <span aria-hidden className="flex gap-1">
        {Array.from({ length: steps }).map((_, index) => (
          <span
            key={index}
            className={cn(
              'h-1 w-[18px] rounded-full',
              index < step ? 'bg-primary' : 'bg-border-strong',
            )}
          />
        ))}
      </span>
    </span>
  )
}

/** The page itself, and beside it what to do next. */
export function WithNext({
  next,
  children,
}: {
  next: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:grid lg:grid-cols-[minmax(0,1fr)_320px]">
      <div className="flex min-w-0 flex-col gap-6 px-4 py-6 lg:px-8 lg:py-7">
        {children}
      </div>
      <aside
        aria-label="What to do next"
        className="flex flex-col gap-7 border-t border-line px-4 py-6 text-[13px] lg:border-t-0 lg:border-l lg:px-[22px]"
      >
        {next}
      </aside>
    </div>
  )
}

/** The one thing to press, in a frame of its own. */
export function NextCard({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="flex flex-col gap-3 rounded-xl border border-border-card p-4">
      <h2 className="m-0 text-sm font-medium">{title}</h2>
      {children}
    </section>
  )
}

export function Beside({
  title,
  children,
}: {
  title: string
  children: React.ReactNode
}) {
  return (
    <section className="flex min-w-0 flex-col items-start gap-2.5">
      <h2 className="m-0 text-sm font-medium">{title}</h2>
      {children}
    </section>
  )
}

export const Quiet = ({ className, ...props }: React.ComponentProps<'p'>) => (
  <p
    className={cn(
      'm-0 text-[12.5px] leading-normal text-muted-foreground',
      className,
    )}
    {...props}
  />
)

type Mark = 'ok' | 'bad' | 'none'

/** Things that happen one after another. */
export function InOrder({
  items,
}: {
  items: Array<{ title: string; more?: React.ReactNode; mark?: Mark }>
}) {
  return (
    <ol className="m-0 flex list-none flex-col gap-3.5 p-0">
      {items.map(({ title, more, mark = 'none' }) => (
        <li key={title} className="flex gap-3">
          <span
            className={cn(
              'mt-px inline-flex size-5 shrink-0 items-center justify-center rounded-full',
              mark === 'ok' && 'bg-ok-soft text-ok-text',
              mark === 'bad' && 'bg-bad-soft text-bad-text',
              mark === 'none' && 'border border-border-strong',
            )}
          >
            {mark === 'ok' ? (
              <CheckIcon className="size-3" aria-hidden />
            ) : null}
            {mark === 'bad' ? <XIcon className="size-3" aria-hidden /> : null}
          </span>
          <span className="min-w-0 [overflow-wrap:anywhere]">
            {title}
            {more ? (
              <span className="block text-[12.5px] text-muted-foreground">
                {more}
              </span>
            ) : null}
          </span>
        </li>
      ))}
    </ol>
  )
}

/** Why something could not be done, where it was asked for. */
export function Problem({ children }: { children: React.ReactNode }) {
  return children ? (
    <p
      role="alert"
      className="m-0 rounded-lg bg-bad-wash px-3 py-2 text-[13px] leading-normal text-bad-ink [overflow-wrap:anywhere]"
    >
      {children}
    </p>
  ) : null
}

export const errorWords = (error: unknown) =>
  error instanceof Error
    ? // The explanation is enough here; an error without one keeps its reference.
      error.message.replace(/(?<!\(\d+\)\.) Reference: \S+$/, '')
    : 'It did not work. Try it again.'
