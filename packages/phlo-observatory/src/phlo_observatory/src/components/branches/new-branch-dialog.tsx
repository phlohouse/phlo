/** Collects and submits the details for a new branch. */
import * as React from 'react'
import { GitBranchIcon } from 'lucide-react'
import { ActionButton } from '@/components/phlo/action-button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Label } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Mono } from '@/components/phlo/status'
import { Said } from '@/components/ui/notice'
import type { BranchRef } from '@/lib/data/api/branches'

export function NewBranchDialog({
  open,
  env,
  refs,
  busy,
  error,
  onClose,
  onCreate,
}: {
  open: boolean
  env: string
  refs: Array<BranchRef>
  busy: boolean
  error?: string
  onClose: () => void
  onCreate: (name: string, fromRef: string) => void
}) {
  const [suffix, setSuffix] = React.useState('')
  const [fromRef, setFromRef] = React.useState(refs[0]?.name ?? '')
  // Someone who types the whole name means the same branch.
  const name = suffix.startsWith(`${env}-`) ? suffix : `${env}-${suffix}`
  const valid =
    /^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(name) && suffix.length > 0
  return (
    <Dialog
      open={open && refs.length > 0}
      onOpenChange={(next) => !next && onClose()}
    >
      <DialogContent className="max-w-[600px]">
        <form
          onSubmit={(event) => {
            event.preventDefault()
            if (valid && fromRef) onCreate(name, fromRef)
          }}
        >
          <DialogHeader className="flex-row items-center gap-2.5">
            <GitBranchIcon className="size-[18px] text-branch" />
            <DialogTitle>New branch</DialogTitle>
          </DialogHeader>
          <DialogBody>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="branch-name">Name</Label>
              <div className="flex items-center">
                <Mono className="rounded-l-lg border border-r-0 border-input bg-raised px-3 py-2">
                  {env}-
                </Mono>
                <Input
                  id="branch-name"
                  value={suffix}
                  onChange={(event) => setSuffix(event.target.value)}
                  required
                  pattern="[A-Za-z0-9][A-Za-z0-9._\-]*"
                  className="rounded-l-none font-mono"
                />
              </div>
              <span className="text-xs text-muted-foreground">
                Letters, numbers, dots, underscores and hyphens.
              </span>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="branch-from">Start from</Label>
              <Select
                id="branch-from"
                value={fromRef}
                onValueChange={setFromRef}
                options={refs.map((ref) => ({
                  value: ref.name,
                  label: `${ref.name} @ ${ref.hash.slice(0, 8)}`,
                }))}
              />
              <span className="text-xs text-muted-foreground">
                The branch starts with the tables as they are there now. What
                changes on it stays on it until someone merges it.
              </span>
            </div>
            {error ? <Said tone="bad">{error}</Said> : null}
          </DialogBody>
          <DialogFooter className="flex-wrap">
            <span className="w-full min-w-0 truncate text-[13px] text-muted-foreground @min-[40rem]/page:w-auto">
              Creates <Mono className="text-xs">{name}</Mono>
            </span>
            <ActionButton
              type="button"
              variant="outline"
              size="lg"
              className="ml-auto bg-card"
              onClick={onClose}
            >
              Cancel
            </ActionButton>
            <ActionButton
              operation="v1_branch_create"
              type="submit"
              size="lg"
              disabled={!valid || !fromRef || busy}
            >
              {busy ? 'Creating…' : 'Create branch'}
            </ActionButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
