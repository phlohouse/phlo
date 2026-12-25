/** Memory, the processor or a disk: how full it is, its last day, and what uses it. */
import { Link } from '@tanstack/react-router'
import { DayTrend } from '@/components/host/day-trend'
import { Bars } from '@/components/ui/bars'
import { FactStrip } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Notice, Said } from '@/components/ui/notice'
import { Block, PickHeader } from '@/components/ui/split'
import { daySlots, dayTicks } from '@/lib/marks'
import { machineNames, notKnown, percent } from '@/lib/system-health'
import { size } from '@/lib/table-facts'
import { moment, useTimeZone } from '@/lib/time'
import { counted, memory } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type { HealthLine, Machine } from '@/lib/system-health'
import type { HostServices } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'
import type { Fact } from '@/components/ui/facts'

type Services = HostServices['items']
type Shown = {
  env: Env
  line: HealthLine
  /** The services that run on this machine. Null when they are on another one. */
  services: Services | null
  now: string
}

export function HealthPane({
  env,
  line,
  services,
  now,
  ...steps
}: Steps & Shown) {
  const Body = bodies[line.part]
  return (
    <>
      <PickHeader
        mark={<StateMark tone={line.mark} />}
        title={line.title}
        {...steps}
      >
        {machineNames[line.machine.id]}
        {line.machine.id === 'containers' ? '. ' : ''}
        {line.machine.id === 'containers' ? aboutMachine : null}
      </PickHeader>
      <Advice line={line} />
      <Body env={env} line={line} services={services} now={now} />
    </>
  )
}

const aboutMachine =
  'The containers run on a machine of their own, such as the virtual machine of Docker on a Mac. Its memory and disk are not those of the computer.'

/** What happens when it runs out, and what someone can do before that. */
function Advice({ line: { part, mark, machine } }: { line: HealthLine }) {
  if (mark !== 'warn' && mark !== 'bad') return null
  const inside = machine.id === 'containers'
  return (
    <Notice tone={mark} strip>
      {part === 'memory'
        ? `Little is left. When nothing is, the system stops programs, and often a large one such as a service. ${
            inside
              ? 'Give this machine more memory in the settings of Docker Desktop, Colima or Podman, or remove a tool you do not use.'
              : 'Close programs, remove a tool you do not use, or give the computer more memory.'
          }`
        : part === 'disk'
          ? `It is nearly full. Loads fail when nothing is left. ${
              inside
                ? 'Delete what is not used, or make the disk larger in the settings of Docker Desktop, Colima or Podman.'
                : 'Delete what is not used, or move the project to a larger disk.'
            }`
          : 'It has been at work without a break for half an hour, so loads and questions take longer.'}
    </Notice>
  )
}

const most = (values: Array<number | null>) => {
  const known = values.filter((value) => value !== null)
  return known.length ? Math.max(...known) : null
}
const said = <T,>(value: T | null, words: (value: T) => string) =>
  value === null ? notKnown : words(value)

/** The last day as a line, below the facts that matter most. */
function Day({
  title,
  facts,
  line,
  now,
  points,
  top,
}: {
  title: string
  facts: ReadonlyArray<Fact>
  line: HealthLine
  now: string
  points: Array<number | null>
  /** What all of it would be. */
  top: number | null
}) {
  const zone = useTimeZone()
  return (
    <>
      <FactStrip items={facts} />
      <Block title={title}>
        <DayTrend
          label={title}
          points={points}
          ticks={dayTicks(now, zone)}
          tone={
            line.mark === 'bad' || line.mark === 'warn' ? line.mark : 'primary'
          }
          most={top ?? undefined}
        />
      </Block>
    </>
  )
}

const history = (machine: Machine, now: string) =>
  daySlots(machine.history, now)

function MemoryBody({ env, line, services, now }: Shown) {
  const { used_bytes: used, total_bytes: total } = line.machine.memory
  const points = history(line.machine, now).map(
    (slot) => slot?.memory_bytes ?? null,
  )
  const words = (bytes: number) => memory(bytes, null)
  return (
    <>
      <Day
        title="In use, 24 hours"
        facts={[
          ['In use', percent(line.share)],
          [
            'Free',
            used === null || total === null ? notKnown : words(total - used),
          ],
          ['In all', said(total, words)],
          ['Most in 24 hours', said(most([...points, used]), words)],
        ]}
        line={line}
        now={now}
        points={points}
        top={total}
      />
      <Users
        env={env}
        services={services}
        of={({ memory_bytes: bytes }) => bytes}
        whole={used}
        says={words}
      />
    </>
  )
}

function ProcessorBody({ env, line, services, now }: Shown) {
  const { cores, processor } = line.machine
  const points = history(line.machine, now).map(
    (slot) => slot?.cpu_percent ?? null,
  )
  const words = (value: number) =>
    `${value < 10 ? value.toFixed(1) : Math.round(value)}%`
  return (
    <>
      <Day
        title="At work, 24 hours"
        facts={[
          ['At work now', said(processor.percent, words)],
          ['Cores', cores ?? notKnown],
          [
            'Most in 24 hours',
            said(most([...points, processor.percent]), words),
          ],
        ]}
        line={line}
        now={now}
        points={points}
        top={100}
      />
      <Users
        env={env}
        services={services}
        // A service counts in cores, and the machine as a whole.
        of={({ cpu_percent: share }) =>
          share === null || !cores ? null : share / cores
        }
        whole={processor.percent}
        says={words}
      />
    </>
  )
}

function DiskBody({ env, line, now }: Shown) {
  const zone = useTimeZone()
  const { disk } = line
  if (!disk) return null
  const { total_bytes: total, free_bytes: free } = disk
  const slots = history(line.machine, now)
  const left = slots.map((slot) => slot?.free_bytes[disk.id] ?? null)
  const at = left.findIndex((bytes) => bytes !== null)
  const since = slots[at]?.at
  return (
    <>
      <Day
        title="In use, 24 hours"
        facts={[
          ['In use', percent(line.share)],
          ['Free', said(free, size)],
          ['In all', said(total, size)],
          [
            since ? `Since ${moment(since, zone, now)}` : 'In 24 hours',
            change(left[at] ?? null, free),
          ],
        ]}
        line={line}
        now={now}
        points={left.map((bytes) =>
          bytes === null || total === null ? null : total - bytes,
        )}
        top={total}
      />
      <Block title="What takes up space">
        <p className="m-0 text-text-2">
          <Link to="/storage" search={{ env }}>
            Storage
          </Link>{' '}
          shows every table and what old versions take, and{' '}
          <Link to="/storage" search={{ env, show: 'computer' }}>
            what else is there
          </Link>
          , such as backups and container images.
        </p>
      </Block>
    </>
  )
}

// Less than this is the coming and going of temporary files.
const NOTICED = 100_000_000

/** "2.1 GB more in use" */
function change(before: number | null, free: number | null) {
  if (before === null || free === null) return notKnown
  const more = before - free
  if (Math.abs(more) < NOTICED) return 'About the same'
  return `${size(Math.abs(more))} ${more > 0 ? 'more' : 'less'} in use`
}

const bodies = { memory: MemoryBody, processor: ProcessorBody, disk: DiskBody }

const SHOWN = 8

/** Which services use the most of it, and how much is not theirs. */
function Users({
  env,
  services,
  of,
  whole,
  says,
}: {
  env: Env
  services: Services | null
  of: (service: Services[number]) => number | null
  whole: number | null
  says: (value: number) => string
}) {
  const using = (services ?? [])
    .map((service) => ({ name: service.service, value: of(service) ?? 0 }))
    .filter(({ value }) => value > 0)
    .sort((one, other) => other.value - one.value)
  const sum = (rows: typeof using) =>
    rows.reduce((total, { value }) => total + value, 0)
  const rest = using.slice(SHOWN)
  const others = whole === null ? 0 : whole - sum(using)
  const rows = [
    ...using.slice(0, SHOWN),
    ...(rest.length
      ? [{ name: counted(rest.length, 'more service'), value: sum(rest) }]
      : []),
    ...(others > 0 ? [{ name: 'Everything else', value: others }] : []),
  ]
  return (
    <Block
      title="What uses it now"
      aside={
        using.length ? (
          <Link to="/services" search={{ env }}>
            All services
          </Link>
        ) : null
      }
    >
      {using.length ? (
        <Bars
          label="What uses it now"
          rows={rows}
          name="name"
          value="value"
          says={says}
        />
      ) : (
        <Said>
          {services
            ? 'No service of the lakehouse uses it, as far as phlo can see.'
            : 'The services of the lakehouse are on the containers’ machine. The computer’s own list of programs says what else uses it.'}
        </Said>
      )}
    </Block>
  )
}
