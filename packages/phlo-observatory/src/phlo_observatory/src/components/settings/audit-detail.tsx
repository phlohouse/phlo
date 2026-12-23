/** One event of the audit log: who did what, whether it was allowed, and its signature. */
import { dayAndClock } from '@/lib/time'
import { number, sentence } from '@/lib/words'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { Block, PickHeader } from '@/components/ui/split'
import type { Steps } from '@/components/activity/cause'
import type { AuditRecord, AuditSignature } from '@/lib/data/api/admin'

const said = (value: string | null | undefined) =>
  value ? sentence(value.replaceAll('_', ' ')) : 'Not said'

const decisions: Record<string, string> = {
  allow: 'Allowed',
  deny: 'Refused',
}

export function AuditDetail({
  record,
  signature,
  zone,
  ...steps
}: Steps & {
  record: AuditRecord
  signature?: AuditSignature
  zone: string
}) {
  const { event } = record
  const refused = event.decision === 'deny'
  const more = event.attributes ?? {}
  return (
    <>
      <PickHeader
        mark={<StateMark tone={refused ? 'bad' : 'ok'} />}
        title={event.action}
        code
        {...steps}
      >
        {event.reason_code ? said(event.reason_code) : null}
      </PickHeader>
      <FactStrip
        items={[
          ['Who', event.actor_subject],
          ['When', dayAndClock(record.sealed_at, zone)],
          ['Allowed?', decisions[event.decision ?? ''] ?? said(event.decision)],
          ['How it ended', said(event.outcome)],
        ]}
      />
      <Block title="What it was done to">
        <Facts
          keyWidth={96}
          items={[
            ['Kind', said(event.resource_type)],
            [
              'Name',
              <span key="name" className="font-mono text-[12.5px]">
                {event.resource_id ?? 'Not said'}
              </span>,
            ],
            ['Done by', said(event.actor_type)],
          ]}
        />
      </Block>
      <Block title="Signature">
        {signature ? (
          <Signed signature={signature} zone={zone} />
        ) : (
          <Said>
            {typeof more.signature_id === 'string'
              ? 'It was signed, but you may not see the signature.'
              : refused
                ? 'It was refused, so nobody signed it.'
                : 'Nobody had to sign this.'}
          </Said>
        )}
      </Block>
      {Object.keys(more).length ? (
        <Block title="More about it">
          <Fold title="Everything phlo wrote down">
            <pre className="m-0 font-mono text-[12px] break-all whitespace-pre-wrap">
              {JSON.stringify(more, null, 2)}
            </pre>
          </Fold>
        </Block>
      ) : null}
      <Block title="Its place in the log">
        <Facts
          keyWidth={96}
          items={[
            ['Number', number(record.sequence_number)],
            ['Hash', <Hash key="own">{record.record_hash}</Hash>],
            ['One before', <Hash key="before">{record.previous_hash}</Hash>],
          ]}
        />
      </Block>
    </>
  )
}

function Hash({ children }: { children: string }) {
  return <span className="font-mono text-[12px] break-all">{children}</span>
}

function Signed({
  signature,
  zone,
}: {
  signature: AuditSignature
  zone: string
}) {
  return (
    <Facts
      keyWidth={96}
      items={[
        ['By', signature.signer_subject],
        ['Meaning', signature.meaning],
        ['When', dayAndClock(signature.signed_at, zone)],
        ['Signed in with', signature.authentication_assurance],
        ['For', signature.action],
        ['On', `${signature.target_type} ${signature.target_id}`],
        ['Version', signature.target_version],
        [
          'Used',
          signature.consumed_at
            ? dayAndClock(signature.consumed_at, zone)
            : 'Not yet',
        ],
        ...(signature.justification
          ? [['Why', signature.justification] as const]
          : []),
        ['Hash', <Hash key="hash">{signature.signature_hash}</Hash>],
      ]}
    />
  )
}
