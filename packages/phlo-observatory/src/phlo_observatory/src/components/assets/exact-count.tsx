/** Shows how many rows a table has, and counts them when the lakehouse does not say. */
import * as React from 'react'
import { getAssetDetail, startAssetExactRowCount } from '@/lib/data/api/assets'
import { cancelQuery, getQuerySession } from '@/lib/data/api/query'
import { exactRowCountValue, isExactRowCountCurrent } from '@/lib/exactRowCount'
import { Button } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import type { QuerySession } from '@/lib/data/api/query'
import type { ApiAssetDetail } from '@/lib/data/api/assets'
import type { Env } from '@/lib/data/types'

type ExactCountObservation = {
  id: string
  source: string
  observedAt: string
  snapshotId: string
  nessieRef: string
}

function isActiveExactCount(session: QuerySession | null): boolean {
  return (
    session != null &&
    ['queued', 'running', 'cancelling'].includes(session.status)
  )
}

function isCurrentExactCount(
  session: QuerySession | null,
  observation: ExactCountObservation | null,
  currentSnapshotId: string | null | undefined,
  verifiedAt: string | null,
): boolean {
  return (
    session?.status === 'completed' &&
    verifiedAt != null &&
    isExactRowCountCurrent(
      exactRowCountValue(session.result?.rows[0]?.row_count),
      currentSnapshotId,
      observation?.snapshotId ?? '',
    )
  )
}

function exactCountMessage({
  observation,
  session,
  currentSnapshotId,
  verifiedAt,
  exactCount,
}: {
  observation: ExactCountObservation
  session: QuerySession | null
  currentSnapshotId: string | null | undefined
  verifiedAt: string | null
  exactCount: string | null
}): string {
  switch (session?.status) {
    case 'completed':
      if (exactCount == null) return 'The count gave no number.'
      if (currentSnapshotId === observation.snapshotId && verifiedAt != null)
        return `Counted ${new Date(verifiedAt).toLocaleString()}`
      return currentSnapshotId && currentSnapshotId !== observation.snapshotId
        ? `${exactCount} when it was counted. The table has changed since.`
        : `${exactCount} when it was counted. It may have changed since.`
    case 'failed':
      return `It could not be counted: ${session.error ?? 'the query engine did not answer'}`
    case 'cancelled':
      return 'The count was stopped.'
    default:
      return 'Counting…'
  }
}

function ExactCountEvidence({
  observation,
  session,
  currentSnapshotId,
  verifiedAt,
}: {
  observation: ExactCountObservation | null
  session: QuerySession | null
  currentSnapshotId: string | null | undefined
  verifiedAt: string | null
}) {
  if (!observation) return null
  const exactCount = exactRowCountValue(session?.result?.rows[0]?.row_count)
  const message = exactCountMessage({
    observation,
    session,
    currentSnapshotId,
    verifiedAt,
    exactCount,
  })
  return <span className="text-xs text-muted-foreground">{message}</span>
}

function ExactCountControl({
  active,
  canCount,
  submitting,
  onCancel,
  onCount,
}: {
  active: boolean
  canCount: boolean
  submitting: boolean
  onCancel: () => void
  onCount: () => void
}) {
  if (active) {
    return (
      <Button size="sm" variant="outline" onClick={onCancel}>
        Stop
      </Button>
    )
  }
  if (!canCount) return null
  return (
    <Button size="sm" variant="outline" disabled={submitting} onClick={onCount}>
      {submitting ? 'Starting…' : 'Count them'}
    </Button>
  )
}

export function ExactRowCount({
  asset,
  env,
}: {
  asset: ApiAssetDetail
  env: Env
}) {
  const [observation, setObservation] =
    React.useState<ExactCountObservation | null>(null)
  const [session, setSession] = React.useState<QuerySession | null>(null)
  const [currentSnapshotId, setCurrentSnapshotId] = React.useState(
    asset.current_snapshot_id,
  )
  const [snapshotVerifiedAt, setSnapshotVerifiedAt] = React.useState<
    string | null
  >(null)
  const [error, setError] = React.useState<string | null>(null)
  const [submitting, setSubmitting] = React.useState(false)

  React.useEffect(() => {
    if (!observation || (session && !isActiveExactCount(session))) return
    let active = true
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const next = await getQuerySession({
          data: { env, id: observation.id },
        })
        if (!active) return
        setError(null)
        setSession(next)
        if (['queued', 'running', 'cancelling'].includes(next.status)) {
          timer = setTimeout(poll, 800)
        }
      } catch {
        if (active) {
          setError('Count session check failed; retrying status lookup.')
          timer = setTimeout(poll, 1500)
        }
      }
    }
    timer = setTimeout(poll, 500)
    return () => {
      active = false
      clearTimeout(timer)
    }
  }, [env, observation, session])

  React.useEffect(() => {
    setCurrentSnapshotId(asset.current_snapshot_id)
  }, [asset.current_snapshot_id])

  React.useEffect(() => {
    if (!observation || session?.status !== 'completed') return
    let active = true
    void getAssetDetail({ data: { env, id: asset.id, tab: 'overview' } })
      .then((detail) => {
        if (active) {
          setCurrentSnapshotId(detail.asset.current_snapshot_id)
          setSnapshotVerifiedAt(new Date().toISOString())
        }
      })
      .catch(() => {
        if (active) {
          setCurrentSnapshotId(null)
          setSnapshotVerifiedAt(null)
        }
      })
    return () => {
      active = false
    }
  }, [asset.id, env, observation, session?.status])

  const submit = async () => {
    setSubmitting(true)
    setError(null)
    try {
      const result = await startAssetExactRowCount({
        data: { env, id: asset.id },
      })
      setObservation({
        id: result.query.id,
        source: result.source,
        observedAt: result.observed_at,
        snapshotId: result.snapshot_id,
        nessieRef: result.nessie_ref,
      })
      setSnapshotVerifiedAt(null)
      setSession(null)
    } catch {
      setError(
        'Exact count is unavailable. Check query-provider support and access.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  const cancel = async () => {
    if (!observation) return
    try {
      setSession(await cancelQuery({ data: { env, id: observation.id } }))
      setError(null)
    } catch {
      setError('Count cancellation could not be confirmed.')
    }
  }

  const active =
    observation != null && (session == null || isActiveExactCount(session))
  const countIsCurrent = isCurrentExactCount(
    session,
    observation,
    currentSnapshotId,
    snapshotVerifiedAt,
  )
  const canCount = asset.row_count == null || observation != null

  return (
    <span className="flex min-w-0 flex-col items-start gap-1 break-normal [overflow-wrap:anywhere]">
      <span>
        {countIsCurrent
          ? exactRowCountValue(session?.result?.rows[0]?.row_count)
          : (asset.row_count?.toLocaleString() ?? 'Not known')}
      </span>
      <ExactCountEvidence
        observation={observation}
        session={session}
        currentSnapshotId={currentSnapshotId}
        verifiedAt={snapshotVerifiedAt}
      />
      {error ? (
        <Said tone="bad" as="span">
          {error}
        </Said>
      ) : null}
      <ExactCountControl
        active={Boolean(active)}
        canCount={canCount}
        submitting={submitting}
        onCancel={cancel}
        onCount={() => void submit()}
      />
    </span>
  )
}
