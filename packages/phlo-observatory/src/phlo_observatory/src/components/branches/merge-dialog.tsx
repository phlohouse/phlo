/** Takes someone from checks to a try to a signed merge of a branch into the live tables. */
import * as React from 'react'
import { ColumnChoices } from '@/components/branches/column-choices'
import { ActionButton } from '@/components/phlo/action-button'
import { SigningNote, useSigning } from '@/components/phlo/signing'
import { Mono } from '@/components/phlo/status'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/field'
import { Textarea } from '@/components/ui/input'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import type { MarkTone } from '@/components/ui/marks'
import type {
  BranchAction,
  BranchCheck,
  BranchRef,
} from '@/lib/data/api/branches'

type Standing = { says: string; tone: MarkTone }

const running: Standing = { says: 'Running…', tone: 'now' }

function checksStand(checks?: Array<BranchCheck>): Standing {
  if (!checks?.length) return { says: 'Not run yet', tone: 'none' }
  const passed = checks.filter((check) => check.status === 'passed').length
  return {
    says: `${passed} of ${checks.length} passed`,
    tone: passed === checks.length ? 'ok' : 'bad',
  }
}

/** The tables that stand in the way, because they changed on both branches. */
function changedOnBoth(trial?: BranchAction) {
  if (!trial || trial.status === 'succeeded') return []
  const { conflicts } = trial.details
  return Array.isArray(conflicts) ? conflicts.map(String) : []
}

function trialStands(trial?: BranchAction): Standing {
  if (!trial) return { says: 'Not tried yet', tone: 'none' }
  if (trial.status === 'succeeded')
    return { says: 'It fits. Nothing was changed.', tone: 'ok' }
  const tables = changedOnBoth(trial)
  return {
    says: tables.length
      ? `Both sides changed ${tables.join(', ')}`
      : 'It does not fit',
    tone: 'bad',
  }
}

function Step({
  name,
  standing,
  children,
}: {
  name: string
  standing: Standing
  children: React.ReactNode
}) {
  return (
    <li className="flex items-center gap-2 border-b border-line-soft px-3 py-1.5 last:border-b-0">
      <StateMark tone={standing.tone} />
      <span className="min-w-0 flex-1 text-[13.5px]">
        {name}
        <span className="block text-[12.5px] text-muted-foreground">
          {standing.says}
        </span>
      </span>
      {children}
    </li>
  )
}

export function MergeDialog({
  open,
  branch,
  target,
  busy,
  error,
  checks,
  trial,
  onClose,
  onChecks,
  onTrial,
  onMerge,
  onMessageChange,
}: {
  open: boolean
  branch: BranchRef
  target: BranchRef
  busy: boolean
  error?: string
  checks?: Array<BranchCheck>
  trial?: BranchAction
  onClose: () => void
  onChecks: () => void
  onTrial: (message: string) => void
  onMerge: (message: string, version: string) => void
  onMessageChange: () => void
}) {
  const [message, setMessage] = React.useState('')
  const [started, setStarted] = React.useState<'checks' | 'trial' | 'merge'>()
  const underWay = busy ? started : undefined
  const signing = useSigning()
  const context = { branch_name: branch.name }
  const version =
    trial?.status === 'succeeded' &&
    typeof trial.details.signature_target_version === 'string'
      ? trial.details.signature_target_version
      : undefined
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-[560px]">
        <DialogHeader>
          <DialogTitle>
            Merge <Mono>{branch.name}</Mono> into <Mono>{target.name}</Mono>
          </DialogTitle>
          <DialogDescription>
            {target.name} gets the tables that changed on this branch. If either
            of the two changes before you merge, you start again.
          </DialogDescription>
        </DialogHeader>
        <DialogBody>
          <div className="flex flex-col gap-1.5">
            <Label htmlFor="merge-message">What changes, and why?</Label>
            <Textarea
              id="merge-message"
              value={message}
              onChange={(event) => {
                setMessage(event.target.value)
                onMessageChange()
              }}
              rows={2}
            />
          </div>
          <ol className="m-0 list-none rounded-lg border border-border p-0">
            <Step
              name="Run the checks"
              standing={underWay === 'checks' ? running : checksStand(checks)}
            >
              <ActionButton
                operation="v1_branch_checks"
                actionContext={context}
                variant="outline"
                disabled={busy}
                onClick={() => {
                  setStarted('checks')
                  onChecks()
                }}
              >
                Run checks
              </ActionButton>
            </Step>
            <Step
              name="Try the merge"
              standing={underWay === 'trial' ? running : trialStands(trial)}
            >
              <ActionButton
                operation="v1_branch_trial_merge"
                actionContext={context}
                variant="outline"
                disabled={busy || !message.trim()}
                onClick={() => {
                  setStarted('trial')
                  onTrial(message.trim())
                }}
              >
                Try it
              </ActionButton>
            </Step>
          </ol>
          {changedOnBoth(trial).length && !underWay ? (
            <ColumnChoices
              key={`${branch.hash}:${target.hash}`}
              branch={branch}
              target={target}
              tables={changedOnBoth(trial)}
              onDecided={() => {
                setStarted('trial')
                onTrial(message.trim())
              }}
            />
          ) : null}
          <SigningNote />
          {error ? <Said tone="bad">{error}</Said> : null}
        </DialogBody>
        <DialogFooter className="flex-wrap">
          <ActionButton variant="outline" onClick={onClose}>
            Cancel
          </ActionButton>
          <ActionButton
            operation="v1_branch_merge"
            actionContext={context}
            disabled={busy || !signing.allowed || !message.trim() || !version}
            onClick={() => {
              if (!version) return
              setStarted('merge')
              onMerge(message.trim(), version)
            }}
          >
            {underWay === 'merge' ? 'Merging…' : 'Sign and merge'}
          </ActionButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
