/** Displays the signed details and payload of an audit record. */
import { Eyebrow } from '@/components/phlo/page'
import { Mono } from '@/components/phlo/status'
import { Heading } from '@/components/ui/heading'
import { Facts } from '@/components/ui/facts'
import { Card } from '@/components/ui/card'
import type { AuditRecord, AuditSignature } from '@/lib/data/api/admin'

export function AuditDetail({
  record,
  signature,
}: {
  record: AuditRecord
  signature?: AuditSignature
}) {
  const event = record.event
  const actorOrReason = describeActorOrReason(record)
  return (
    <>
      <div className="flex flex-col gap-1.5">
        <Eyebrow>Event #{record.sequence_number}</Eyebrow>
        <Heading level={2}>{event.action}</Heading>
        <Mono className="truncate text-xs">
          {event.resource_type ?? 'resource'} · {event.resource_id ?? '—'}
        </Mono>
      </div>
      <div className="flex flex-col gap-1.5">
        <div className="text-[13.5px] text-muted-foreground">
          {actorOrReason.label}
        </div>
        <div className="text-[13.5px] leading-normal">
          {actorOrReason.value}
        </div>
      </div>
      <Facts
        keyWidth={96}
        items={[
          ['Decision', event.decision ?? '—'],
          ['Outcome', event.outcome ?? '—'],
        ]}
      />
      <SignatureEvidence event={event} signature={signature} />
      <div className="flex flex-col gap-1.5">
        <div className="text-[13.5px] text-muted-foreground">
          Linked resource
        </div>
        <Mono className="truncate text-xs">
          {event.resource_type ?? 'resource'} · {event.resource_id ?? '—'}
        </Mono>
      </div>
      {event.attributes && Object.keys(event.attributes).length > 0 ? (
        <details className="text-[13px]">
          <summary className="cursor-pointer text-muted-foreground">
            Raw event attributes
          </summary>
          <pre className="m-0 overflow-x-auto rounded-[10px] border border-border bg-card p-3 text-[11px] whitespace-pre-wrap break-all">
            {JSON.stringify(event.attributes, null, 2)}
          </pre>
        </details>
      ) : null}
      <div className="flex flex-col gap-1 xl:mt-auto">
        <div className="text-[13.5px] text-muted-foreground">Record hash</div>
        <div className="font-mono text-[11.5px] break-all text-text-3">
          {record.record_hash}
        </div>
        <div className="font-mono text-[11.5px] break-all text-text-3">
          Previous: {record.previous_hash}
        </div>
      </div>
    </>
  )
}

function SignatureEvidence({
  event,
  signature,
}: {
  event: AuditRecord['event']
  signature?: AuditSignature
}) {
  return signature ? (
    <Card className="gap-2.5 p-3.5">
      <Eyebrow>Signature manifest</Eyebrow>
      <Facts
        keyWidth={96}
        items={[
          ['Signed by', signature.signer_subject],
          ['Meaning', signature.meaning],
          ['Signed at', signature.signed_at],
          ['Assurance', signature.authentication_assurance],
          ['Action', signature.action],
          ['Record', `${signature.target_type} · ${signature.target_id}`],
          ['Revision', signature.target_version],
          ['Consumed', signature.consumed_at ?? 'Not consumed'],
          ...(signature.justification
            ? [['Justification', signature.justification] as const]
            : []),
          ['Signature', signature.signature_hash],
        ]}
      />
    </Card>
  ) : (
    <div
      className={
        event.decision === 'deny'
          ? 'rounded-[10px] border border-bad-line bg-bad-wash px-3.5 py-3 text-[13px] text-bad-ink'
          : 'rounded-[10px] border border-border bg-card px-3.5 py-3 text-[13px] text-muted-foreground'
      }
    >
      {typeof event.attributes?.signature_id === 'string'
        ? 'Signature evidence is linked, but its manifest is not accessible to your account.'
        : event.decision === 'deny'
          ? 'This action was refused. No signature evidence is recorded.'
          : 'No signature evidence is recorded for this action.'}
    </div>
  )
}

function describeActorOrReason(record: AuditRecord) {
  const event = record.event
  return event.reason_code
    ? { label: 'Reason', value: event.reason_code }
    : {
        label: 'Actor',
        value: `${event.actor_subject} (${event.actor_type ?? 'unknown'}) · ${record.sealed_at}`,
      }
}
