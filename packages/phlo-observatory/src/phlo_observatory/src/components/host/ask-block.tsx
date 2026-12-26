/** Ends a pane: who may do this, and how to do it without these pages. */
import { getRouteApi } from '@tanstack/react-router'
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
  const { audited } = getRouteApi('/_app').useRouteContext()
  return (
    <ListPad className="flex flex-col gap-2.5">
      <FromATerminal command={command} helperRuns={helperRuns} onRun={onRun} />
      <Said>
        Only admins can do this.
        {audited ? ' It is recorded in the audit log.' : ''}
      </Said>
    </ListPad>
  )
}
