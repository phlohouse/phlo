/** Says who is on a problem, and lets someone take it so that others do not start too. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import {
  clearIncidentOperationKey,
  createIncident,
  incidentOperationKey,
} from '@/lib/data/api/incidents'
import { isPast } from '@/lib/reasons'
import { ActionButton } from '@/components/phlo/action-button'
import { Said } from '@/components/ui/notice'
import type { ReasonDetail } from '@/lib/data/api/activity'
import type { IncidentRecord } from '@/lib/data/api/incidents'
import type { Env } from '@/lib/data/types'

const incidentTables = 100

/** The open incident about these tables, if someone opened one. */
export function incidentFor(
  incidents: Array<IncidentRecord>,
  assets: Array<string>,
) {
  const stopped = new Set(assets)
  return incidents.find(
    (incident) =>
      incident.status !== 'resolved' &&
      incident.kind === 'failed_loads' &&
      [incident.asset_id, ...incident.asset_ids].some((id) => stopped.has(id)),
  )
}

export function Owner({
  env,
  reason,
  incidents,
  me,
}: {
  env: Env
  reason: ReasonDetail
  incidents: Array<IncidentRecord> | null
  me: string
}) {
  const router = useRouter()
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState<string>()
  // Shown until the page has read the incidents again.
  const [taken, setTaken] = React.useState<IncidentRecord>()
  const assets = reason.tables
    .filter((table) => !isPast(table.state))
    .map((table) => table.asset_id)
  if (!incidents)
    return (
      <p className="m-0 text-text-2">
        Incidents could not be read, so phlo cannot say.
      </p>
    )
  const incident = incidentFor(incidents, assets) ?? taken
  if (incident)
    return (
      <p className="m-0 text-text-2">
        {incident.owner
          ? incident.owner === me
            ? 'You are. '
            : `${incident.owner} is. `
          : 'An incident is open, with nobody on it. '}
        <Link
          to="/incidents/$incidentId"
          params={{ incidentId: incident.id }}
          search={{ env }}
        >
          Open the incident
        </Link>
      </p>
    )
  const first = assets[0]
  if (!first) return <p className="m-0 text-text-2">Nobody needs to be.</p>
  async function take(asset: string) {
    setBusy(true)
    setError(undefined)
    const intent = `${reason.id}:${reason.first_failed_at}`
    try {
      const opened = await createIncident({
        data: {
          env,
          idempotency_key: incidentOperationKey(env, 'new', 'take', intent),
          asset_id: asset,
          kind: 'failed_loads',
          title: reason.title,
          evidence_id: `run:${reason.latest_run_id}`,
          evidence: { reason_id: reason.id, run_id: reason.latest_run_id },
          severity: assets.length > 10 ? 'high' : 'medium',
          owner: me,
          asset_ids: assets.slice(0, incidentTables),
          description: reason.detail.slice(0, 2000),
          notify_qa: false,
          pause_downstream: false,
        },
      })
      clearIncidentOperationKey(env, 'new', 'take', intent)
      setTaken(opened)
      await router.invalidate()
    } catch (caught) {
      setError(
        caught instanceof Error ? caught.message : 'It could not be taken.',
      )
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <p className="m-0 text-text-2">
        Nobody yet. Take it so others don’t start too.
      </p>
      <ActionButton
        variant="outline"
        className="self-start"
        disabled={busy}
        onClick={() => void take(first)}
      >
        {busy ? 'Taking it…' : 'I’ll take it'}
      </ActionButton>
      {error ? <Said tone="bad">{error}</Said> : null}
    </>
  )
}
