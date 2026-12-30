/** Keeps observed pre-merge checks visible outside the approval dialog. */
import { CircleCheckIcon, CircleDashedIcon, CircleXIcon } from 'lucide-react'
import { ActionButton } from '@/components/phlo/action-button'
import { Said } from '@/components/ui/notice'
import { Block } from '@/components/ui/split'
import { useCan } from '@/lib/capability-pages'
import { checkNames } from './check-names'
import type { BranchCheck } from '@/lib/data/api/branches'

const said = {
  none: 'not run yet',
  passed: 'passed',
  failed: 'failed',
  unavailable: 'could not run',
}

export function BranchReadiness({
  checks,
  busy,
  onChecks,
  branchName,
}: {
  checks?: Array<BranchCheck>
  busy: boolean
  onChecks: () => void
  branchName?: string
}) {
  const merges = useCan('branches')('merge')
  return (
    <Block
      title="Checks"
      aside={
        <ActionButton
          operation="v1_branch_checks"
          actionContext={branchName ? { branch_name: branchName } : undefined}
          variant="link"
          disabled={busy}
          onClick={onChecks}
        >
          Run checks
        </ActionButton>
      }
    >
      <ul className="m-0 list-none flex flex-col gap-1.5 p-0">
        {(['contracts', 'tests', 'audits'] as const).map((name) => {
          const check = checks?.find((item) => item.name === name)
          const status = check?.status ?? 'none'
          const Icon =
            status === 'passed'
              ? CircleCheckIcon
              : status === 'failed'
                ? CircleXIcon
                : CircleDashedIcon
          return (
            <li key={name} className="flex items-start gap-2">
              <Icon
                className={`mt-0.5 size-3.5 shrink-0 ${status === 'passed' ? 'text-ok-text' : status === 'failed' ? 'text-bad-text' : 'text-muted-foreground'}`}
              />
              <div className="min-w-0">
                <p className="m-0 text-[13px]">
                  {checkNames[name]}{' '}
                  <span className="text-text-3">{said[status]}</span>
                </p>
                {check?.message ? (
                  <p className="m-0 text-xs leading-relaxed text-muted-foreground">
                    {check.message}
                  </p>
                ) : null}
                {check?.run_id ? (
                  <p
                    className="m-0 truncate font-mono text-xs text-muted-foreground"
                    title={check.run_id}
                  >
                    {check.run_id}
                  </p>
                ) : null}
              </div>
            </li>
          )
        })}
      </ul>
      <Said className="mt-2">
        They look at the branch as it is now.
        {merges ? ' After that you try the merge, and then approve it.' : null}
      </Said>
    </Block>
  )
}
