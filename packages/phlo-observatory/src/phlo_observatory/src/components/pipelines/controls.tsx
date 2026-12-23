/** Confirms pipeline operations and preserves idempotent retries. */
import * as React from 'react'
import { ActionButton as Button } from '@/components/phlo/action-button'
import type { ActionContext } from '@/lib/data/api/action-availability'

type ActionState =
  | { kind: 'idle' | 'pending' | 'accepted' }
  | { kind: 'failed'; message: string }

export function ConfirmedAction({
  storageKey,
  confirmation,
  actionLabel,
  acceptedMessage,
  execute,
  operation,
  actionContext,
}: {
  storageKey: string
  confirmation: string
  actionLabel: string
  acceptedMessage: string
  execute: (idempotencyKey: string) => Promise<void>
  operation?: string
  actionContext?: ActionContext
}) {
  const [confirmed, setConfirmed] = React.useState(false)
  const [state, setState] = React.useState<ActionState>({ kind: 'idle' })
  const submitting = React.useRef(false)

  async function submit() {
    if (!confirmed || submitting.current || state.kind === 'accepted') return
    submitting.current = true
    setState({ kind: 'pending' })
    const idempotencyKey =
      sessionStorage.getItem(storageKey) ?? crypto.randomUUID()
    sessionStorage.setItem(storageKey, idempotencyKey)
    try {
      await execute(idempotencyKey)
      sessionStorage.removeItem(storageKey)
      setState({ kind: 'accepted' })
    } catch (error) {
      setState({
        kind: 'failed',
        message:
          error instanceof Error ? error.message : 'Action request failed.',
      })
    } finally {
      submitting.current = false
    }
  }

  return (
    <div className="flex flex-col gap-2 rounded-lg border border-line p-3">
      <label className="flex items-start gap-2 text-sm">
        <input
          type="checkbox"
          checked={confirmed}
          disabled={state.kind === 'pending' || state.kind === 'accepted'}
          onChange={(event) => setConfirmed(event.target.checked)}
          className="mt-1"
        />
        {confirmation}
      </label>
      <Button
        operation={operation}
        actionContext={actionContext}
        disabled={
          !confirmed || state.kind === 'pending' || state.kind === 'accepted'
        }
        onClick={() => void submit()}
      >
        {state.kind === 'pending'
          ? 'Submitting…'
          : state.kind === 'failed'
            ? `Retry ${actionLabel.toLowerCase()}`
            : actionLabel}
      </Button>
      {state.kind === 'failed' ? (
        <p role="alert" className="m-0 text-sm text-bad-text">
          {state.message} Retrying reuses the same operation key. Check current
          state if the response was lost.
        </p>
      ) : null}
      {state.kind === 'accepted' ? (
        <p role="status" className="m-0 text-sm">
          {acceptedMessage}
        </p>
      ) : null}
    </div>
  )
}
