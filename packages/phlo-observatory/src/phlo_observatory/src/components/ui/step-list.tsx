/** What was done, one step after the other: each with its mark, its time, and what it said folded under it. */
import { CheckIcon, LoaderCircleIcon, XIcon } from 'lucide-react'
import { Fold } from '@/components/ui/fold'
import { span } from '@/lib/time'
import { cn } from '@/lib/utils'
import type { LucideIcon } from 'lucide-react'
import type * as React from 'react'

export type DoneStep = {
  name: React.ReactNode
  state: 'done' | 'now' | 'failed'
  seconds?: number
  said?: string
  /** It is a part of the step above it. */
  inside?: boolean
}

const marks: Record<
  DoneStep['state'],
  { Icon: LucideIcon; look: string; says: string }
> = {
  done: { Icon: CheckIcon, look: 'text-ok-text', says: 'Done' },
  now: {
    Icon: LoaderCircleIcon,
    look: 'animate-spin text-primary',
    says: 'Going on now',
  },
  failed: { Icon: XIcon, look: 'text-bad-text', says: 'Failed' },
}

const Said = ({ children }: { children: string }) => (
  <pre className="m-0 max-h-64 overflow-auto rounded-md bg-sunken px-2.5 py-1.5 font-mono text-[12px] leading-5 [overflow-wrap:anywhere] whitespace-pre-wrap text-text-2">
    {children}
  </pre>
)

export function StepList({
  label,
  steps,
}: {
  label: string
  steps: Array<DoneStep>
}) {
  return (
    <ol aria-label={label} className="m-0 list-none p-0 text-[13px]">
      {steps.map(({ name, state, seconds, said, inside }, at) => {
        const { Icon, look, says } = marks[state]
        return (
          <li
            key={at}
            className={cn(
              'border-b border-line-soft px-3 py-1.5 last:border-b-0',
              inside && 'pl-9',
            )}
          >
            <div className="flex items-center gap-2.5">
              <Icon
                role="img"
                aria-label={says}
                className={cn('size-3.5 shrink-0', look)}
              />
              <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                {name}
              </span>
              <span className="shrink-0 text-[12.5px] text-muted-foreground tabular-nums">
                {seconds === undefined ? '' : span(seconds)}
              </span>
            </div>
            {said ? (
              <div className="mt-1 ml-6">
                {state === 'failed' ? (
                  <Said>{said}</Said>
                ) : (
                  <Fold title="What it said">
                    <Said>{said}</Said>
                  </Fold>
                )}
              </div>
            ) : null}
          </li>
        )
      })}
    </ol>
  )
}
