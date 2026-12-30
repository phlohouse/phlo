/** Retained evidence can be archived or reconciled, never silently promoted. */
import * as React from 'react'
import { BranchesLink } from '@/components/branches/branches-link'
import { ActionButton } from '@/components/phlo/action-button'
import { ActionGroup } from '@/components/ui/action-group'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Said } from '@/components/ui/notice'
import { Textarea } from '@/components/ui/input'
import { FactGrid } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { Labelled } from '@/components/ui/field'
import type {
  CandidateEvidence,
  SourceHandoff,
} from '@/lib/data/api/candidate-evidence'

export function EvidenceStatus({
  evidence,
}: {
  evidence?: CandidateEvidence | null
}) {
  if (!evidence)
    return (
      <p className="m-0 text-xs text-muted-foreground">
        Nobody has looked at whether it can be merged.
      </p>
    )
  return (
    <div className="grid gap-2 text-xs">
      <p
        role="status"
        className={
          evidence.stale ? 'm-0 text-warn-ink' : 'm-0 text-muted-foreground'
        }
      >
        {evidence.stale
          ? 'A branch has changed since this was written down, so it says nothing about now.'
          : evidence.eligible_for_release
            ? 'It is as it was loaded. Someone still has to review and sign it before the merge.'
            : 'It can’t be merged.'}{' '}
        {evidence.reason}
      </p>
      <Fold title="The commits it is about">
        <FactGrid
          className="mt-2"
          items={Object.entries(evidence)
            .filter(([key]) => key.endsWith('hash'))
            .map(
              ([key, value]) =>
                [key.replaceAll('_', ' '), value ?? 'Not recorded'] as const,
            )}
        />
      </Fold>
    </div>
  )
}

export function ArchiveEvidenceAction({
  archived,
  reason,
  operation,
  disabled,
  onChange,
}: {
  archived: boolean
  reason?: string | null
  operation: string
  disabled?: boolean
  onChange: (input: { archived: boolean; reason: string }) => Promise<void>
}) {
  const [open, setOpen] = React.useState(false)
  const [note, setNote] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  async function apply() {
    setBusy(true)
    setError('')
    try {
      await onChange({ archived: !archived, reason: note.trim() })
      setOpen(false)
      setNote('')
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'That did not work.')
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <ActionButton
        variant="outline"
        operation={operation}
        disabled={disabled}
        onClick={() => {
          setError('')
          setOpen(true)
        }}
      >
        {archived ? 'Bring it back' : 'Archive'}
      </ActionButton>
      <Dialog open={open} onOpenChange={(value) => !busy && setOpen(value)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {archived ? 'Bring it back' : 'Archive it'}
            </DialogTitle>
          </DialogHeader>
          <DialogBody>
            <p className="text-[13px]">
              {archived
                ? 'It shows up in the list of files again.'
                : 'It leaves the list of files. phlo still keeps it, and you can bring it back.'}
            </p>
            {reason ? (
              <p className="text-xs text-muted-foreground">
                Why it was archived: {reason}
              </p>
            ) : null}
            <Labelled label="Reason">
              <Textarea
                value={note}
                maxLength={1000}
                onChange={(event) => setNote(event.target.value)}
                className="min-h-24"
              />
            </Labelled>
            {error ? <Said tone="bad">{error}</Said> : null}
          </DialogBody>
          <DialogFooter>
            <ActionButton
              variant="outline"
              disabled={busy}
              onClick={() => setOpen(false)}
            >
              Cancel
            </ActionButton>
            <ActionButton
              operation={operation}
              disabled={busy || !note.trim()}
              onClick={() => void apply()}
            >
              {busy ? 'Working…' : archived ? 'Bring it back' : 'Archive it'}
            </ActionButton>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  )
}

export function SourceHandoffPanel({
  operation,
  load,
  disabled,
}: {
  operation: string
  load: () => Promise<SourceHandoff>
  disabled?: boolean
}) {
  const [handoff, setHandoff] = React.useState<SourceHandoff>()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  async function read() {
    setBusy(true)
    setError('')
    setHandoff(undefined)
    try {
      setHandoff(await load())
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : 'The files could not be read.',
      )
    } finally {
      setBusy(false)
    }
  }
  function download(value: SourceHandoff) {
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(value, null, 2)], { type: 'application/json' }),
    )
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `phlo-${value.kind}-source-review.json`
    anchor.click()
    URL.revokeObjectURL(url)
  }
  return (
    <section
      aria-label="Files for a review"
      className="grid min-w-0 gap-3 rounded-lg border border-line p-3 text-xs"
    >
      <ActionGroup>
        <ActionButton
          operation={operation}
          variant="outline"
          disabled={busy || disabled}
          onClick={() => void read()}
        >
          {busy
            ? 'Reading them…'
            : handoff
              ? 'Read them again'
              : 'Get the files for a review'}
        </ActionButton>
      </ActionGroup>
      <p className="m-0 text-muted-foreground">
        These are the files that load the table, for someone to look at before
        the merge. Reading them changes nothing.
      </p>
      {error ? <Said tone="bad">{error}</Said> : null}
      {handoff ? (
        <>
          <EvidenceStatus evidence={handoff.candidate_evidence} />
          <ul className="m-0 grid min-w-0 list-none gap-2 p-0">
            {handoff.files.map((file) => (
              <li key={file.path}>
                <Fold title={file.path}>
                  <p className="break-all text-muted-foreground">
                    SHA-256 {file.sha256}
                  </p>
                  <pre
                    role="region"
                    aria-label={`Source file ${file.path}`}
                    tabIndex={0}
                    className="max-h-64 max-w-full overflow-auto rounded bg-background p-3"
                  >
                    {file.content}
                  </pre>
                </Fold>
              </li>
            ))}
          </ul>
          <p className="m-0 text-muted-foreground">
            It would be merged into{' '}
            <span className="break-all font-mono">
              {handoff.release.target_ref}
            </span>
            . Someone has to sign that merge.
          </p>
          {handoff.release.blocked_reason ? (
            <Said tone="warn">{handoff.release.blocked_reason}</Said>
          ) : null}
          <div className="flex flex-wrap items-center gap-3">
            <ActionButton variant="outline" onClick={() => download(handoff)}>
              Download them
            </ActionButton>
            {handoff.release.source_ref ? (
              <BranchesLink
                search={{
                  env: handoff.env,
                  branch: handoff.release.source_ref,
                }}
                className="text-link"
              >
                See the branch and its checks
              </BranchesLink>
            ) : null}
          </div>
        </>
      ) : null}
    </section>
  )
}
