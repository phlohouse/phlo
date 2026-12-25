/** How full the lakehouse's computer is, in a few lines beside the last day. */
import { Link } from '@tanstack/react-router'
import { ColumnBars, Meter, StateMark } from '@/components/ui/marks'
import { Block, Line, Lines } from '@/components/ui/split'
import { daySlots } from '@/lib/marks'
import { linesOf, machineNames, notKnown } from '@/lib/system-health'
import { clock } from '@/lib/time'
import type { HostHealth } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'
import type { HealthLine } from '@/lib/system-health'

export function Computer({
  env,
  health,
  zone,
  now,
}: {
  env: Env
  /** Null when it could not be read. */
  health: HostHealth | null
  zone: string
  now: string
}) {
  return health?.machines.map((machine) => (
    <Block
      key={machine.id}
      title={machineNames[machine.id]}
      aside={
        <Link to="/system-health" search={{ env }}>
          System health
        </Link>
      }
    >
      <Lines label={machineNames[machine.id]}>
        {linesOf(machine).map((line) => (
          <Line
            key={line.id}
            mark={<StateMark tone={line.mark} />}
            aside={
              <span className="flex items-center gap-3 tabular-nums">
                <span className="truncate">{line.says}</span>
                <Drawn line={line} zone={zone} now={now} />
              </span>
            }
          >
            <Link
              to="/system-health"
              search={{ env, pick: line.id }}
              className="text-foreground hover:text-link"
            >
              {line.title}
            </Link>
          </Line>
        ))}
      </Lines>
    </Block>
  ))
}

/** How much of it is in use, and for a processor, which changes all the time, its last day. */
function Drawn({
  line: { part, machine, share, mark },
  zone,
  now,
}: {
  line: HealthLine
  zone: string
  now: string
}) {
  if (part !== 'processor' || !machine.history.length)
    return share === null ? null : <Meter share={share} tone={mark} />
  return (
    <span className="w-24 shrink-0">
      <ColumnBars
        label="Processor in the last 24 hours"
        tone="quiet"
        className="h-3.5 gap-0"
        top={100}
        bars={daySlots(machine.history, now).map((slot) => {
          const busy = slot?.cpu_percent ?? null
          return {
            value: busy ?? 0,
            says: `${slot ? `${clock(slot.at, zone)}: ` : ''}${busy === null ? notKnown : `${Math.round(busy)}%`}`,
          }
        })}
      />
    </span>
  )
}
