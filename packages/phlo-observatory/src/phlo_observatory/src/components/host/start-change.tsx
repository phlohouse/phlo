/**
 * Asks before something larger starts: what it does, and what it leaves alone. Once it
 * goes on the bar at the bottom follows it, so this closes.
 */
import { FromATerminal, Points } from '@/components/host/change-dialog'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Popover, PopoverContent, PopoverTitle } from '@/components/ui/menu'
import { Said } from '@/components/ui/notice'
import { useStart } from '@/lib/use-work'
import type * as React from 'react'
import type { Change } from '@/components/host/change-dialog'
import type { Env } from '@/lib/data/types'

export function StartChange({
  env,
  change,
  helperRuns,
  ready = true,
  from,
  onClose,
  children,
}: {
  env: Env
  change: Change
  helperRuns: boolean
  /** Whether what the change needs to know is filled in. */
  ready?: boolean
  /** The button that asks. The question stands under it, and in a window without one. */
  from?: Element
  onClose: () => void
  /** What the change needs to know first. */
  children?: React.ReactNode
}) {
  const { start, busy, error } = useStart(env)
  const can = helperRuns && ready && !busy
  const go = () =>
    void start({ kind: change.kind, details: change.details }).then(
      (job) => job && onClose(),
    )
  const onOpenChange = (open: boolean) => (open ? undefined : onClose())
  const says = (
    <>
      {children}
      <Points title="What will change" points={change.changes} />
      <Points title="What stays the same" points={change.stays} />
      <FromATerminal
        command={change.command}
        helperRuns={helperRuns}
        onRun={can ? go : null}
      />
      {error ? <Said tone="bad">{error}</Said> : null}
    </>
  )
  const buttons = (
    <>
      <Button variant="outline" onClick={onClose}>
        Cancel
      </Button>
      <Button disabled={!can} onClick={go}>
        {busy ? 'Starting…' : change.action}
      </Button>
    </>
  )
  return from ? (
    <Popover open onOpenChange={onOpenChange}>
      <PopoverContent
        anchor={from}
        align="end"
        className="flex max-h-[min(560px,var(--available-height))] w-[min(420px,calc(100vw-24px))] flex-col text-[13px]"
      >
        <div className="flex min-h-0 flex-col gap-3 overflow-y-auto px-4 pt-3 pb-3.5">
          <PopoverTitle className="m-0 text-[14px] font-medium">
            {change.title}
          </PopoverTitle>
          {says}
        </div>
        <div className="flex shrink-0 justify-end gap-2 border-t border-line px-4 py-2.5">
          {buttons}
        </div>
      </PopoverContent>
    </Popover>
  ) : (
    <Dialog open onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{change.title}</DialogTitle>
        </DialogHeader>
        <DialogBody className="flex flex-col gap-4">{says}</DialogBody>
        <DialogFooter>{buttons}</DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
