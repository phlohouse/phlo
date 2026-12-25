/** Confirms pipeline operations and preserves idempotent retries. */
import * as React from 'react'
import { ActionButton } from '@/components/phlo/action-button'
import { Said } from '@/components/ui/notice'
import { CheckLine } from '@/components/ui/checkbox'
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
  disabled = false,
}: {
  storageKey: string
  confirmation: string
  actionLabel: string
  acceptedMessage: string
  execute: (idempotencyKey: string) => Promise<void>
  operation?: string
  actionContext?: ActionContext
  /** What it needs is not filled in yet. */
  disabled?: boolean
}) {
  const [confirmed, setConfirmed] = React.useState(false)
  const [state, setState] = React.useState<ActionState>({ kind: 'idle' })
  const submitting = React.useRef(false)

  async function submit() {
    if (
      disabled ||
      !confirmed ||
      submitting.current ||
      state.kind === 'accepted'
    )
      return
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
      <CheckLine
        checked={confirmed}
        disabled={state.kind === 'pending' || state.kind === 'accepted'}
        onCheckedChange={(on) => setConfirmed(on)}
      >
        {confirmation}
      </CheckLine>
      <ActionButton
        operation={operation}
        actionContext={actionContext}
        disabled={
          disabled ||
          !confirmed ||
          state.kind === 'pending' ||
          state.kind === 'accepted'
        }
        onClick={() => void submit()}
      >
        {state.kind === 'pending'
          ? 'Submitting…'
          : state.kind === 'failed'
            ? `Retry ${actionLabel.toLowerCase()}`
            : actionLabel}
      </ActionButton>
      {state.kind === 'failed' ? (
        <Said tone="bad">
          {state.message} Retrying reuses the same operation key. Check current
          state if the response was lost.
        </Said>
      ) : null}
      {state.kind === 'accepted' ? (
        <Said tone="info">{acceptedMessage}</Said>
      ) : null}
    </div>
  )
}
