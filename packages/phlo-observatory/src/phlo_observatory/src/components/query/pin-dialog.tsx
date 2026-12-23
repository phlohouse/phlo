/** Keeps a query's answer with an incident, as evidence for whoever works on it. */
import * as React from 'react'
import {
  getQueryIncidentTargets,
  pinQueryToIncident,
} from '@/lib/data/api/query'
import { incidentOperationKey } from '@/lib/data/api/incidents'
import { ActionButton } from '@/components/phlo/action-button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import type { IncidentRecord } from '@/lib/data/api/incidents'
import type { QuerySession } from '@/lib/data/api/query'

export function PinQueryDialog({
  env,
  session,
  open,
  onOpenChange,
  onPinned,
}: {
  env: string
  session?: QuerySession
  open: boolean
  onOpenChange: (open: boolean) => void
  onPinned: (id: string) => void
}) {
  const [targets, setTargets] = React.useState<Array<IncidentRecord>>([])
  const [target, setTarget] = React.useState('')
  const [error, setError] = React.useState<string>()
  const [busy, setBusy] = React.useState(false)
  React.useEffect(() => {
    if (!open) return
    let stopped = false
    setBusy(true)
    setError(undefined)
    setTarget('')
    getQueryIncidentTargets({ data: { env } }).then(
      (page) => {
        if (!stopped) {
          setTargets(page.incidents)
          setBusy(false)
        }
      },
      (caught) => {
        if (!stopped) {
          setError(
            caught instanceof Error
              ? caught.message
              : 'Could not load incidents.',
          )
          setBusy(false)
        }
      },
    )
    return () => {
      stopped = true
    }
  }, [open, env])
  const pin = async () => {
    const incident = targets.find((item) => item.id === target)
    if (!incident || !session || session.env !== env) return
    setBusy(true)
    setError(undefined)
    try {
      const updated = await pinQueryToIncident({
        data: {
          env,
          id: session.id,
          incident_id: incident.id,
          version: incident.version,
          idempotency_key: incidentOperationKey(
            env,
            incident.id,
            'pin',
            `${session.id}:${incident.version}`,
          ),
        },
      })
      setTargets((items) =>
        items.map((item) => (item.id === updated.id ? updated : item)),
      )
      onPinned(updated.id)
      onOpenChange(false)
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : 'Could not pin query evidence.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-[520px]">
        <DialogHeader>
          <DialogTitle>Pin query to incident</DialogTitle>
        </DialogHeader>
        <DialogBody>
          <p className="m-0 text-[13px] text-muted-foreground">
            Pins the completed {session?.engine} execution in {env}. Incident
            readers see execution identity, not confidential SQL or result rows.
          </p>
          <label className="text-[13px]" htmlFor="pin-incident">
            Incident
          </label>
          <Select
            id="pin-incident"
            value={target}
            onValueChange={setTarget}
            options={[
              { value: '', label: busy ? 'Loading…' : 'Choose an incident' },
              ...targets.map((item) => ({
                value: item.id,
                label: `#${item.id} · ${item.title}`,
              })),
            ]}
          />
          {!busy && !targets.length && !error ? (
            <p className="text-[13px]">No incidents in this environment.</p>
          ) : null}
          {error ? <Said tone="bad">{error}</Said> : null}
        </DialogBody>
        <DialogFooter>
          <ActionButton variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </ActionButton>
          <ActionButton disabled={busy || !target} onClick={pin}>
            {busy ? 'Working…' : 'Pin execution'}
          </ActionButton>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
