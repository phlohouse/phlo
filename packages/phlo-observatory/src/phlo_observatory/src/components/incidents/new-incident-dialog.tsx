/** Collects and submits the fields required to create an incident. */
import * as React from 'react'
import { FileWarningIcon, XIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { CheckLine, ChoiceItem, RadioGroup } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldLabel, Label } from '@/components/ui/field'
import { Input, Textarea } from '@/components/ui/input'
import { Mono } from '@/components/phlo/status'
import { severitySchema } from '@/lib/data/api/incidents'
import { counted } from '@/lib/words'
import { incidentKinds } from '@/components/incidents/list'
import { Said } from '@/components/ui/notice'
import type { z } from 'zod'

export interface NewIncidentValues {
  title: string
  kind: string
  assets: Array<string>
  severity: z.infer<typeof severitySchema>
  owner: string
  description: string
  notifyQa: boolean
  pauseDownstream: boolean
}

export function NewIncidentDialog({
  open,
  busy,
  error,
  assets,
  owners = [],
  onClose,
  onCreate,
}: {
  open: boolean
  busy: boolean
  error?: string
  assets: Array<string>
  owners?: Array<string>
  onClose: () => void
  onCreate: (values: NewIncidentValues) => void
}) {
  const [title, setTitle] = React.useState('')
  const [kind, setKind] = React.useState('data_quality')
  const [tokens, setTokens] = React.useState<Array<string>>([])
  const [assetDraft, setAssetDraft] = React.useState('')
  const [severity, setSeverity] =
    React.useState<NewIncidentValues['severity']>('medium')
  const [owner, setOwner] = React.useState('')
  const [description, setDescription] = React.useState('')
  const [notifyQa, setNotifyQa] = React.useState(false)
  const [pauseDownstream, setPauseDownstream] = React.useState(false)
  const complete =
    title.trim() !== '' && tokens.length > 0 && description.trim() !== ''
  const addAsset = () => {
    const value = assetDraft.trim()
    if (value && !tokens.includes(value))
      setTokens((current) => [...current, value])
    setAssetDraft('')
  }
  return (
    <Dialog open={open} onOpenChange={(value) => !value && onClose()}>
      <DialogContent className="max-w-[640px]">
        <form
          className="flex min-h-0 flex-col"
          onSubmit={(event) => {
            event.preventDefault()
            onCreate({
              title: title.trim(),
              kind: kind.trim(),
              assets: tokens,
              severity,
              owner: owner.trim(),
              description: description.trim(),
              notifyQa,
              pauseDownstream,
            })
          }}
        >
          <DialogHeader className="flex-row items-center gap-2.5">
            <FileWarningIcon className="size-[18px] text-bad" aria-hidden />
            <DialogTitle>New incident</DialogTitle>
          </DialogHeader>
          <DialogBody>
            <Field>
              <FieldLabel>Title</FieldLabel>
              <Input
                required
                maxLength={500}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
              />
            </Field>
            <div className="flex flex-col gap-1.5">
              <span id="incident-kind" className="text-[13.5px] font-medium">
                Kind
              </span>
              <RadioGroup
                aria-labelledby="incident-kind"
                value={kind}
                onValueChange={(value) => setKind(String(value))}
              >
                {Object.entries(incidentKinds).map(([value, label]) => (
                  <ChoiceItem key={value} value={value}>
                    {label}
                  </ChoiceItem>
                ))}
              </RadioGroup>
            </div>
            <div className="grid gap-4 @min-[40rem]/page:grid-cols-2">
              <div className="flex flex-col gap-1.5">
                <span
                  id="incident-severity"
                  className="text-[13.5px] font-medium"
                >
                  Severity
                </span>
                <RadioGroup
                  aria-labelledby="incident-severity"
                  value={severity}
                  onValueChange={(value) =>
                    setSeverity(severitySchema.parse(value))
                  }
                >
                  {severitySchema.options.map((value) => (
                    <ChoiceItem key={value} value={value}>
                      {value[0].toUpperCase() + value.slice(1)}
                    </ChoiceItem>
                  ))}
                </RadioGroup>
                <span className="text-[12.5px] text-muted-foreground">
                  How soon someone has to look at it.
                </span>
              </div>
              <div className="flex flex-col gap-1.5">
                <Label htmlFor="incident-owner">Owner</Label>
                <Input
                  id="incident-owner"
                  list="incident-owners"
                  maxLength={512}
                  value={owner}
                  onChange={(event) => setOwner(event.target.value)}
                  placeholder="Unassigned"
                />
                <datalist id="incident-owners">
                  {owners.map((value) => (
                    <option key={value} value={value} />
                  ))}
                </datalist>
              </div>
            </div>
            <div className="flex flex-col gap-1.5">
              <Label htmlFor="incident-asset">Tables it affects</Label>
              <div className="flex flex-wrap items-center gap-1.5">
                {tokens.map((asset) => (
                  <span
                    key={asset}
                    className="inline-flex items-center gap-1 rounded bg-soft px-2 py-1"
                  >
                    <Mono>{asset}</Mono>
                    <Button
                      variant="ghost"
                      size="icon-xs"
                      aria-label={`Remove ${asset}`}
                      onClick={() =>
                        setTokens((current) =>
                          current.filter((value) => value !== asset),
                        )
                      }
                    >
                      <XIcon className="size-3.5" />
                    </Button>
                  </span>
                ))}
                <Input
                  id="incident-asset"
                  list="incident-assets"
                  maxLength={512}
                  value={assetDraft}
                  onChange={(event) => setAssetDraft(event.target.value)}
                  onBlur={addAsset}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter' || event.key === ',') {
                      event.preventDefault()
                      addAsset()
                    }
                  }}
                  placeholder="Add a table…"
                  className="min-w-[140px] flex-1"
                />
                <datalist id="incident-assets">
                  {assets.map((asset) => (
                    <option key={asset} value={asset} />
                  ))}
                </datalist>
              </div>
              <span className="text-[12.5px] text-muted-foreground">
                {tokens.length
                  ? counted(tokens.length, 'table')
                  : 'Add the tables this affects. Press Enter to add.'}
              </span>
            </div>
            <Field>
              <FieldLabel>What’s wrong</FieldLabel>
              <Textarea
                required
                rows={4}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="What you saw, and where"
              />
            </Field>
            <div className="flex flex-col gap-2.5">
              <CheckLine
                checked={notifyQa}
                onCheckedChange={(checked) => setNotifyQa(checked === true)}
              >
                Tell QA, where alerts for QA are set up to go
              </CheckLine>
              <CheckLine
                checked={pauseDownstream}
                onCheckedChange={(checked) =>
                  setPauseDownstream(checked === true)
                }
              >
                Pause the schedules of gold tables built from these
              </CheckLine>
              <span className="text-xs text-muted-foreground">
                Schedules start again when it is resolved. If one of these does
                not work, the incident says so.
              </span>
            </div>
            {error ? <Said tone="bad">{error}</Said> : null}
          </DialogBody>
          <DialogFooter>
            <span className="hidden text-[13px] text-muted-foreground @min-[40rem]/page:inline">
              {complete
                ? 'It is kept, also after it is resolved'
                : 'Needs a title, a table and what’s wrong'}
            </span>
            <Button
              type="button"
              variant="outline"
              size="lg"
              className="ml-auto bg-card"
              onClick={onClose}
            >
              Cancel
            </Button>
            <Button type="submit" size="lg" disabled={busy || !complete}>
              {busy ? 'Creating…' : 'Create incident'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
