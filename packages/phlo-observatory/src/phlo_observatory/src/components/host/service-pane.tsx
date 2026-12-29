/** One service: how it is doing, its last day, what it works with, and its log. */
import { Link } from '@tanstack/react-router'
import { getActivityLogs } from '@/lib/data/api/activity'
import {
  daySlots,
  dayTicks,
  serviceMarks,
  serviceMarksWords,
} from '@/lib/marks'
import { lasting, moment, span, useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { memory } from '@/lib/words'
import { LogLines, plainLines } from '@/components/activity/run-lines'
import { Button } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { DayTrend } from '@/components/host/day-trend'
import { FirstStep, OpenWebPage } from '@/components/host/open-tool'
import { Marks, StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import {
  Block,
  BlockPair,
  Line,
  Lines,
  PickHeader,
} from '@/components/ui/split'
import { JobStrip, useJobAbout } from '@/components/work/strip'
import type { Steps } from '@/components/activity/cause'
import type * as React from 'react'
import type {
  OnServiceChange,
  ServiceChange,
} from '@/components/host/service-change'
import type { HostJob } from '@/lib/data/api/host'
import type { OnHost, ServiceNow } from '@/lib/services'
import type { Env } from '@/lib/data/types'

export function LastDay({
  host,
  zone,
  now,
}: {
  host: OnHost
  zone: string
  now: string
}) {
  const marks = serviceMarks(host.history, zone, now)
  return (
    <Marks
      label={`${host.service}, last 24 hours: ${serviceMarksWords(marks)}`}
      marks={marks}
    />
  )
}

export function ServicePane({
  env,
  service,
  all,
  jobs,
  now,
  onChange,
  onPick,
  ...steps
}: Steps & {
  env: Env
  service: ServiceNow
  all: Array<ServiceNow>
  /** What the computer did lately. */
  jobs: Array<HostJob>
  now: string
  onChange: OnServiceChange | null
  /** Shows another service. */
  onPick: (id: string) => void
}) {
  const zone = useTimeZone()
  const { id, host, ours } = service
  const going = useJobAbout(env, (job) => about(job).includes(id))
  return (
    <>
      <PickHeader
        mark={<StateMark tone={service.mark} />}
        title={id}
        {...steps}
        actions={
          <>
            {ours && onChange && !going ? (
              <ChangeIt service={service} onChange={onChange} />
            ) : null}
            <OpenWebPage service={id} quiet />
          </>
        }
      >
        {service.about ?? 'A service of this lakehouse.'}
        {onChange && host?.carries_pages
          ? ' These pages need it, so they cannot stop it.'
          : null}
      </PickHeader>
      {going ? <JobStrip env={env} {...going} /> : null}
      {service.detail && !going ? (
        <Notice tone={service.mark === 'bad' ? 'bad' : 'warn'} strip>
          {service.detail}
        </Notice>
      ) : null}
      <FirstStep service={id} env={env} />
      <HowItIs service={service} now={now} />
      {host ? <Day host={host} zone={zone} now={now} /> : null}
      {host ? <Around service={id} all={all} onPick={onPick} /> : null}
      <Changes service={id} jobs={jobs} zone={zone} now={now} />
      <ServiceLog env={env} service={id} zone={zone} />
    </>
  )
}

function HowItIs({ service, now }: { service: ServiceNow; now: string }) {
  const { host } = service
  return (
    <FactStrip
      items={[
        ['State', service.says],
        [
          'Memory',
          host?.memory_bytes
            ? memory(host.memory_bytes, host.memory_limit_bytes)
            : 'Not known',
        ],
        [
          'Answers in',
          service.answers_in === null
            ? 'Not measured'
            : service.answers_in < 1
              ? `${Math.max(1, Math.round(service.answers_in * 1000))} ms`
              : span(service.answers_in),
        ],
        ['Up for', host?.since ? lasting(host.since, now) : 'Not known'],
      ]}
    />
  )
}

function ChangeIt({
  service: { id, stopped, host },
  onChange,
}: {
  service: ServiceNow
  onChange: OnServiceChange
}) {
  const ask = (what: ServiceChange) => (event: React.MouseEvent) =>
    onChange(what, id, event.currentTarget)
  if (stopped) return <Button onClick={ask('start')}>Start</Button>
  return (
    <>
      {host?.can_stop ? (
        <Button variant="outline" onClick={ask('stop')}>
          Stop
        </Button>
      ) : null}
      <Button onClick={ask('restart')}>Restart</Button>
    </>
  )
}

/** Its memory and processor over the last day. */
function Day({ host, zone, now }: { host: OnHost; zone: string; now: string }) {
  const slots = daySlots(host.history, now)
  const limit = host.memory_limit_bytes
  const ticks = dayTicks(now, zone)
  return (
    <BlockPair>
      <Block
        title="Memory, 24 hours"
        aside={limit ? `Limit ${memory(limit, null)}` : null}
      >
        <DayTrend
          label="Memory over the last 24 hours"
          points={slots.map((slot) => slot?.memory_bytes ?? null)}
          ticks={ticks}
          tone={host.close_to_limit ? 'warn' : 'primary'}
          most={limit ?? undefined}
        />
      </Block>
      <Block
        title="Processor, 24 hours"
        aside={
          host.cpu_percent === null ? null : `Now ${percent(host.cpu_percent)}`
        }
      >
        <DayTrend
          label="Share of one processor core over the last 24 hours"
          points={slots.map((slot) => slot?.cpu_percent ?? null)}
          ticks={ticks}
        />
      </Block>
    </BlockPair>
  )
}

const percent = (value: number) =>
  `${value < 10 ? value.toFixed(1) : Math.round(value)}% of a core`

function Around({
  service,
  all,
  onPick,
}: {
  service: string
  all: Array<ServiceNow>
  onPick: (id: string) => void
}) {
  const known = new Map(all.map((each) => [each.id, each]))
  const needs = known.get(service)?.host?.needs ?? []
  const needed = all.flatMap((each) =>
    each.host?.needs.includes(service) ? each.id : [],
  )
  const lines = (label: string, names: Array<string>, none: string) =>
    names.length ? (
      <Lines label={label}>
        {names.map((name) => {
          const other = known.get(name)
          return (
            <Line
              key={name}
              mark={<StateMark tone={other?.mark ?? 'none'} />}
              aside={other?.says}
            >
              {other ? (
                <Button
                  variant="link"
                  className="text-foreground"
                  onClick={() => onPick(name)}
                >
                  {name}
                </Button>
              ) : (
                name
              )}
            </Line>
          )
        })}
      </Lines>
    ) : (
      <Said>{none}</Said>
    )
  return (
    <BlockPair>
      <Block title="What it needs">
        {lines('What it needs', needs, 'Nothing else.')}
      </Block>
      <Block title="What needs it">
        {lines('What needs it', needed, 'No other service.')}
      </Block>
    </BlockPair>
  )
}

const jobSays: Record<HostJob['state'], string> = {
  waiting: 'Waiting',
  running: 'Going on now',
  done: 'Done',
  failed: 'Did not work',
  refused: 'Refused',
  interrupted: 'Broken off',
  stopped: 'Stopped',
}

const about = ({ details: { services } }: HostJob) =>
  Array.isArray(services) ? services : []

/** What was done to the services lately, and by whom. */
export function ChangeFacts({
  jobs,
  zone,
  now,
}: {
  jobs: Array<HostJob>
  zone: string
  now: string
}) {
  return (
    <Facts
      keyWidth={96}
      items={jobs.map((job) => [
        moment(job.asked_at, zone, now),
        <span key={job.id}>
          {[job.title, about(job).join(', ')].filter(Boolean).join(': ')}
          <span className="text-text-3">
            , {jobSays[job.state].toLowerCase()}, asked for by {job.asked_by}
          </span>
        </span>,
      ])}
    />
  )
}

function Changes({
  service,
  jobs,
  zone,
  now,
}: {
  service: string
  jobs: Array<HostJob>
  zone: string
  now: string
}) {
  const own = jobs.filter((job) => about(job).includes(service)).slice(0, 5)
  return own.length ? (
    <Block title="Changed lately">
      <ChangeFacts jobs={own} zone={zone} now={now} />
    </Block>
  ) : null
}

function ServiceLog({
  env,
  service,
  zone,
}: {
  env: Env
  service: string
  zone: string
}) {
  const read = useRead(['service-log', env, service], () =>
    getActivityLogs({ data: { env, hours: 24, service, limit: 60 } }),
  )
  const { entries = [], file_lines: file = [] } = read.value ?? {}
  // The file has every line, and the entries of its service only the problems.
  const lines = file.length
    ? plainLines(file).slice(0, 60)
    : entries.map((entry, index) => ({
        key: index,
        at: entry.at,
        level: entry.level,
        text: entry.count > 1 ? `${entry.text} (×${entry.count})` : entry.text,
      }))
  return (
    <Block
      title="Log"
      flush
      aside={
        <Link
          to="/logs"
          search={{ env, service, show: 'everything', range: '24h' }}
        >
          All lines
        </Link>
      }
    >
      {lines.length ? (
        <div className="pb-1.5">
          <LogLines label={`Log of ${service}`} zone={zone} lines={lines} />
        </div>
      ) : (
        <div className="px-3 pb-2.5">
          <Ready read={read} lines={8}>
            {() => <Said>It has written nothing in the last 24 hours.</Said>}
          </Ready>
        </div>
      )}
    </Block>
  )
}
