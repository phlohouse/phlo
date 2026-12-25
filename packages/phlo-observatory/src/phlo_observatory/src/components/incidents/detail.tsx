/** One incident: what phlo knows about it, what people did, and what is left to do. */
import * as React from 'react'
import { Link, useRouter } from '@tanstack/react-router'
import { dayAndClock, useTimeZone } from '@/lib/time'
import { counted, listed, tableName } from '@/lib/words'
import { deliveries } from '@/components/incidents/events'
import { FollowUps } from '@/components/incidents/follow-ups'
import { IncidentHistory } from '@/components/incidents/history'
import {
  NOBODY,
  incidentKinds,
  incidentStates,
  incidentWords,
} from '@/components/incidents/list'
import { Investigation } from '@/components/incidents/investigation'
import { IncidentRuns } from '@/components/incidents/runs'
import { Button } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Labelled } from '@/components/ui/field'
import { Fold } from '@/components/ui/fold'
import { Input, Textarea } from '@/components/ui/input'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import { SidePanel, SideSection } from '@/components/ui/side'
import { Line, Lines } from '@/components/ui/split'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { formatJobLabel } from '@/lib/utils'
import { incidentOperationKey, updateIncident } from '@/lib/data/api/incidents'
import { incidentEvidenceValue } from './evidence'
import type {
  IncidentRecord,
  getIncidentDetail,
} from '@/lib/data/api/incidents'
import type { Fact } from '@/components/ui/facts'

type Detail = Awaited<ReturnType<typeof getIncidentDetail>>
export type Doing = {
  pending: boolean
  run: (work: () => Promise<unknown>, done?: () => void) => Promise<void>
}

export function IncidentDetail({
  env,
  incident,
  timeline,
  followUps,
  runs,
  investigation,
}: Detail & { env: string }) {
  const router = useRouter()
  const zone = useTimeZone()
  const [pending, setPending] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const run: Doing['run'] = async (work, done) => {
    if (pending) return
    setPending(true)
    setError(undefined)
    try {
      await work()
      done?.()
      await router.invalidate()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'That did not work.')
    } finally {
      setPending(false)
    }
  }
  const change = (update: Update, what = 'update') =>
    updateIncident({
      data: {
        env,
        id: incident.id,
        version: incident.version,
        idempotency_key: incidentOperationKey(
          env,
          incident.id,
          what,
          `${incident.version}:${JSON.stringify(update)}`,
        ),
        update,
      },
    })
  const open = followUps.filter((item) => !item.completed_at).length
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:grid lg:grid-cols-[minmax(0,1fr)_320px] lg:overflow-hidden">
      <section
        aria-label="What is known about it"
        className="@container flex min-w-0 shrink-0 flex-col lg:min-h-0 lg:overflow-y-auto"
      >
        <FactStrip
          items={[
            [
              'State',
              <span key="state" className="flex items-center gap-2">
                <StateMark tone={incidentStates[incident.status].tone} />
                {incidentStates[incident.status].says}
              </span>,
            ],
            ['Severity', incidentWords(incident.severity)],
            ['Owner', incident.owner ?? NOBODY],
            ['Opened', dayAndClock(incident.created_at, zone)],
          ]}
        />
        {error ? (
          <Said tone="bad" className="border-b border-line px-3 py-1.5">
            {error}
          </Said>
        ) : null}
        <Tabs
          defaultValue={incident.status === 'resolved' ? 'after' : 'known'}
          className="shrink-0"
        >
          <TabsList aria-label="About the incident">
            <TabsTrigger value="known">What is known</TabsTrigger>
            <TabsTrigger value="runs">Runs</TabsTrigger>
            <TabsTrigger value="history">What was done</TabsTrigger>
            <TabsTrigger value="after">
              Left to do{open ? ` (${open})` : ''}
            </TabsTrigger>
          </TabsList>
          <TabsContent value="known">
            <Investigation
              env={env}
              incident={incident}
              timeline={timeline}
              investigation={investigation}
              runs={runs}
              zone={zone}
            />
          </TabsContent>
          <TabsContent value="runs">
            <IncidentRuns env={env} runs={runs} zone={zone} />
          </TabsContent>
          <TabsContent value="history">
            <IncidentHistory timeline={timeline} zone={zone} />
          </TabsContent>
          <TabsContent value="after">
            <FollowUps
              env={env}
              incident={incident}
              timeline={timeline}
              items={followUps}
              pending={pending}
              run={run}
            />
          </TabsContent>
        </Tabs>
      </section>
      <SidePanel aria-label="About it">
        <About
          env={env}
          incident={incident}
          timeline={timeline}
          investigation={investigation}
          zone={zone}
        />
        <Sent
          effects={incident.effects}
          pending={pending}
          onRetry={() =>
            void run(() => change({ retry_effects: true }, 'retry-effects'))
          }
        />
        <ChangeIt
          key={incident.version}
          incident={incident}
          pending={pending}
          onOwner={(owner) => void run(() => change({ owner }))}
          onComment={(comment) => void run(() => change({ comment }))}
        />
      </SidePanel>
    </div>
  )
}

type Update = Parameters<typeof updateIncident>[0]['data']['update']

function TableLinks({ env, tables }: { env: string; tables: Array<string> }) {
  return (
    <span className="flex flex-col gap-0.5">
      {tables.map((asset) => (
        <Link
          key={asset}
          to="/assets/$assetId"
          params={{ assetId: asset }}
          search={{ env }}
          title={asset}
          className="truncate font-mono text-[12.5px]"
        >
          {tableName(asset)}
        </Link>
      ))}
    </span>
  )
}

const MOST = 12

/** The tables on one side of this one, or nothing when there are none. */
function neighbours(
  env: string,
  name: string,
  tables: Array<string>,
): Array<Fact> {
  if (!tables.length) return []
  const more = tables.length - MOST
  return [
    [
      name,
      <React.Fragment key={name}>
        <TableLinks env={env} tables={tables.slice(0, MOST)} />
        {more > 0 ? <Said>And {counted(more, 'more', 'more')}.</Said> : null}
      </React.Fragment>,
    ],
  ]
}

function whereFrom(timeline: Detail['timeline'], env: string): Array<Fact> {
  const branch = incidentEvidenceValue(timeline, [
    'branch',
    'branch_name',
    'source_ref',
    'ref',
  ])
  const job = incidentEvidenceValue(timeline, ['job', 'job_name', 'pipeline'])
  return [
    ...(branch
      ? [
          [
            'Branch',
            <Link
              key="branch"
              to="/branches"
              search={{ env, branch }}
              className="block truncate font-mono text-[12.5px]"
            >
              {branch}
            </Link>,
          ] as const,
        ]
      : []),
    ...(job
      ? [
          [
            'Job',
            <Link
              key="job"
              to="/pipelines/$jobName"
              params={{ jobName: job }}
              search={{ env }}
              className="block truncate font-mono text-[12.5px]"
            >
              {formatJobLabel(job)}
            </Link>,
          ] as const,
        ]
      : []),
  ]
}

function About({
  env,
  incident,
  timeline,
  investigation,
  zone,
}: Pick<Detail, 'incident' | 'timeline' | 'investigation'> & {
  env: string
  zone: string
}) {
  const tables = incident.asset_ids.length
    ? incident.asset_ids
    : [incident.asset_id]
  const asset = 'asset' in investigation ? investigation.asset : undefined
  return (
    <>
      <Said>
        {incident.description || 'Nobody has written what happened yet.'}
      </Said>
      <Facts
        keyWidth={84}
        items={[
          [
            tables.length === 1 ? 'Table' : 'Tables',
            <TableLinks key="tables" env={env} tables={tables} />,
          ],
          ...neighbours(
            env,
            'Made from',
            asset?.dependencies.map((key) => key.join('/')) ?? [],
          ),
          ...neighbours(
            env,
            'Used by',
            asset?.downstream?.map(({ id }) => id) ?? [],
          ),
          ...whereFrom(timeline, env),
          [
            'Kind',
            incidentKinds[incident.kind] ?? incidentWords(incident.kind),
          ],
          ['Changed', dayAndClock(incident.updated_at, zone)],
        ]}
      />
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        <Link to="/map" search={{ env, table: incident.asset_id }}>
          See it on the map
        </Link>
        <Link
          to="/assets/$assetId"
          params={{ assetId: incident.asset_id }}
          search={{ env, tab: 'history' }}
        >
          Earlier versions of the table
        </Link>
      </div>
    </>
  )
}

type Effect = IncidentRecord['effects'][number]

/** How it went, or that there was nothing to do. */
function effectWords({ kind, status, schedules }: Effect) {
  const known = status === 'delivered' || status === 'failed'
  if (kind === 'pause' && status === 'delivered')
    return schedules?.length
      ? `Paused: ${listed(schedules.map(formatJobLabel), schedules.length)}`
      : 'There was nothing to pause: no gold table with a schedule is built from it'
  return deliveries[kind][known ? status : 'waits']
}

function Sent({
  effects,
  pending,
  onRetry,
}: {
  effects: IncidentRecord['effects']
  pending: boolean
  onRetry: () => void
}) {
  if (!effects.length) return null
  return (
    <SideSection title="What phlo did">
      <Lines label="What phlo did">
        {effects.map((effect) => {
          const { status } = effect
          return (
            <React.Fragment key={effect.id}>
              <Line
                mark={
                  <StateMark
                    tone={
                      status === 'delivered'
                        ? 'ok'
                        : status === 'failed'
                          ? 'bad'
                          : 'now'
                    }
                  />
                }
                aside={
                  effect.attempts > 1
                    ? counted(effect.attempts, 'try', 'tries')
                    : null
                }
              >
                {effectWords(effect)}
              </Line>
              {effect.error ? (
                <li>
                  <Said tone="bad">{effect.error}</Said>
                </li>
              ) : null}
            </React.Fragment>
          )
        })}
      </Lines>
      {effects.some(({ status }) => status === 'failed') ? (
        <Button
          variant="outline"
          className="self-start"
          disabled={pending}
          onClick={onRetry}
        >
          Try again
        </Button>
      ) : null}
    </SideSection>
  )
}

/** Hand it to someone, or say something about it. */
function ChangeIt({
  incident,
  pending,
  onOwner,
  onComment,
}: {
  incident: IncidentRecord
  pending: boolean
  onOwner: (owner: string | null) => void
  onComment: (comment: string) => void
}) {
  const [owner, setOwner] = React.useState(incident.owner ?? '')
  const [comment, setComment] = React.useState('')
  return (
    <>
      <Labelled label="Say something about it">
        <Textarea
          rows={2}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
        />
      </Labelled>
      <Button
        variant="outline"
        className="self-start"
        disabled={pending || !comment.trim()}
        onClick={() => onComment(comment.trim())}
      >
        Add comment
      </Button>
      <Fold title="Change who owns it">
        <div className="flex items-end gap-1.5 pt-1.5">
          <Labelled label="Owner" className="min-w-0 flex-1">
            <Input
              value={owner}
              maxLength={512}
              onChange={(event) => setOwner(event.target.value)}
            />
          </Labelled>
          <Button
            variant="outline"
            disabled={pending || owner === (incident.owner ?? '')}
            onClick={() => onOwner(owner.trim() || null)}
          >
            Save
          </Button>
        </div>
      </Fold>
    </>
  )
}
