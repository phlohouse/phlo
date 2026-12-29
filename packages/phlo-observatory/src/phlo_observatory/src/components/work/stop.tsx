/** Stops something that goes on, after a question under the button. */
import * as React from 'react'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import {
  Popover,
  PopoverContent,
  PopoverTitle,
  PopoverTrigger,
} from '@/components/ui/menu'
import { Said } from '@/components/ui/notice'
import { stopWork } from '@/lib/stop-work'
import { lookAtWork } from '@/lib/use-work'
import { errorWords } from '@/lib/words'
import { jobWords } from '@/lib/work'
import type { WorkItem } from '@/lib/data/api/work'
import type { Env } from '@/lib/data/types'

type Stoppable = Pick<WorkItem, 'id' | 'what' | 'run' | 'job'>

const leaves = ({ what, job }: Stoppable) =>
  job
    ? (jobWords(job).stop ??
      'phlo stops it where it is. What it has done so far stays as it is.')
    : what === 'backfill'
      ? 'The days that are loaded stay as they are, and you can load the rest later.'
      : 'What is already written stays as it is, and you can run it again later.'

export function StopWork({
  env,
  item,
  variant = 'ghost',
  size,
  onStopped,
}: {
  env: Env
  item: Stoppable
  variant?: 'ghost' | 'outline'
  size?: 'sm'
  onStopped?: () => void
}) {
  const [open, setOpen] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const { run } = item
  const look = { variant, size }
  async function stop() {
    setBusy(true)
    setError(null)
    try {
      await stopWork(env, item)
      setOpen(false)
      lookAtWork()
      onStopped?.()
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setBusy(false)
    }
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          run ? (
            <ActionButton
              operation="v1_run_cancel"
              actionContext={{ run_id: run.run_id }}
              {...look}
            />
          ) : (
            <Button {...look} />
          )
        }
      >
        Stop
      </PopoverTrigger>
      <PopoverContent align="end" className="w-[340px] text-[13px]">
        <div className="flex flex-col gap-1.5 px-4 pt-3 pb-3">
          <PopoverTitle className="m-0 text-[14px] font-medium">
            Stop this?
          </PopoverTitle>
          <p className="m-0 text-text-2">{leaves(item)}</p>
          {error ? <Said tone="bad">{error}</Said> : null}
        </div>
        <div className="flex justify-end gap-2 border-t border-line px-4 py-2.5">
          <Button variant="outline" onClick={() => setOpen(false)}>
            Let it go on
          </Button>
          <Button
            variant="destructive"
            disabled={busy}
            onClick={() => void stop()}
          >
            {busy ? 'Stopping…' : 'Stop it'}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}
