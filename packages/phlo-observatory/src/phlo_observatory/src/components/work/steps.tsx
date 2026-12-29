/** The steps of something that goes on or is over, each with its state and how long it took. */
import * as React from 'react'
import { CheckIcon, LoaderCircleIcon, MinusIcon, XIcon } from 'lucide-react'
import { cn } from '@/lib/utils'
import { sentence } from '@/lib/words'
import { took } from '@/lib/work'
import type { LucideIcon } from 'lucide-react'
import type { StepState } from '@/lib/data/api/host'

const looks: Record<
  StepState,
  { icon: LucideIcon | null; tone: string; says: string }
> = {
  worked: { icon: CheckIcon, tone: 'text-ok-text', says: 'Done' },
  running: {
    icon: LoaderCircleIcon,
    tone: 'animate-spin text-link motion-reduce:animate-none',
    says: 'Going on now',
  },
  failed: { icon: XIcon, tone: 'text-bad-text', says: 'Did not work' },
  stopped: { icon: MinusIcon, tone: 'text-text-3', says: 'Stopped' },
  not_reached: { icon: MinusIcon, tone: 'text-faint', says: 'Not reached' },
  coming: { icon: null, tone: '', says: 'Still to come' },
}

/** One shape for each state, the same wherever a step shows. */
export function StepMark({
  state,
  className,
}: {
  state: StepState
  className?: string
}) {
  const { icon: Icon, tone, says } = looks[state]
  return Icon ? (
    <Icon
      role="img"
      aria-label={says}
      className={cn('size-3.5 shrink-0', tone, className)}
    />
  ) : (
    <span
      role="img"
      aria-label={says}
      className={cn(
        'inline-flex size-3.5 shrink-0 items-center justify-center',
        className,
      )}
    >
      <span className="size-2 rounded-full border-[1.5px] border-faint" />
    </span>
  )
}

export type Step = {
  key?: string
  name: React.ReactNode
  about: React.ReactNode
  state: StepState
  seconds: number | null
  usual_seconds?: number | null
}

/** Goes on by itself between two reads, and while nothing can be read. */
function Ticking({ from }: { from: number }) {
  const [more, setMore] = React.useState({ from, seconds: 0 })
  React.useEffect(() => {
    const began = performance.now()
    const timer = window.setInterval(
      () => setMore({ from, seconds: (performance.now() - began) / 1000 }),
      1000,
    )
    return () => window.clearInterval(timer)
  }, [from])
  return sentence(took(from + (more.from === from ? more.seconds : 0)))
}

const usually = (seconds: number) =>
  seconds < 0.1 ? sentence(took(seconds)) : `About ${took(seconds)}`

function timeOf({ state, seconds, usual_seconds: usual }: Step) {
  if (state === 'not_reached') return 'Not reached'
  if (state === 'coming') return usual ? usually(usual) : ''
  if (seconds === null) return ''
  return state === 'running' ? (
    <Ticking from={seconds} />
  ) : (
    sentence(took(seconds))
  )
}

/** Whether phlo put things back by itself once this had gone wrong. */
const wentBack = (steps: ReadonlyArray<Step>, at: number) =>
  steps[at - 1]?.state === 'failed' &&
  steps[at].state !== 'not_reached' &&
  steps[at].state !== 'coming'

export function StepList({
  steps,
  label = 'Steps',
  roomy = false,
}: {
  steps: ReadonlyArray<Step>
  label?: string
  /** On a page of its own there is room around each. */
  roomy?: boolean
}) {
  return (
    <ol
      aria-label={label}
      className="m-0 flex list-none flex-col p-0 text-[13px]"
    >
      {steps.map((step, at) => {
        const { key, name, about, state } = step
        const loud = state === 'running' || state === 'failed'
        return (
          <React.Fragment key={key ?? at}>
            {wentBack(steps, at) ? (
              <li className="border-y border-line bg-sunken px-3 py-1 text-[12.5px] text-muted-foreground">
                Then phlo went back by itself
              </li>
            ) : null}
            <li
              className={cn(
                'grid grid-cols-[14px_minmax(0,1fr)_auto] gap-x-2.5 px-3',
                roomy ? 'py-2' : 'py-1.5',
                state === 'running' && 'bg-primary-soft',
                state === 'failed' && 'bg-bad-wash',
              )}
            >
              <span className="flex h-5 items-center">
                <StepMark state={state} />
              </span>
              <span className="min-w-0">
                <span
                  className={cn(
                    'block leading-5 [overflow-wrap:anywhere]',
                    loud && 'font-medium',
                    (state === 'coming' || state === 'not_reached') &&
                      'text-text-2',
                  )}
                >
                  {name}
                </span>
                {about ? (
                  <span
                    className={cn(
                      'block text-[12.5px]',
                      state === 'failed'
                        ? 'text-bad-ink [overflow-wrap:anywhere]'
                        : 'truncate text-muted-foreground',
                    )}
                  >
                    {about}
                  </span>
                ) : null}
              </span>
              <span className="text-[12.5px] leading-5 text-muted-foreground tabular-nums">
                {timeOf(step)}
              </span>
            </li>
          </React.Fragment>
        )
      })}
    </ol>
  )
}
