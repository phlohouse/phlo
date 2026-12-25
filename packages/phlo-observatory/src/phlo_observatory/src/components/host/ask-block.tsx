/** Ends a pane: who may do this, and how to do it without these pages. */
import { FromATerminal } from '@/components/host/change-dialog'
import { Said } from '@/components/ui/notice'
import { ListPad } from '@/components/ui/split'

export function ByAdmins({
  command,
  helperRuns,
  onRun,
}: {
  command: string
  helperRuns: boolean
  onRun: (() => void) | null
}) {
  return (
    <ListPad className="flex max-w-2xl flex-col gap-2.5">
      <FromATerminal command={command} helperRuns={helperRuns} onRun={onRun} />
      <Said>Only admins can do this. It is recorded in the audit log.</Said>
    </ListPad>
  )
}
