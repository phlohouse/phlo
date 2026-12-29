/** The lines of a run's log that say most, in a pane. */
import { Link } from '@tanstack/react-router'
import { readFewLines } from '@/lib/use-run-log'
import { useRead } from '@/lib/use-read'
import { tableName } from '@/lib/words'
import { LogLines } from '@/components/activity/run-lines'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import { Block } from '@/components/ui/split'
import type { Env } from '@/lib/data/types'

export function FewLines({
  env,
  runId,
  table,
  title,
  otherwise,
  zone,
  every,
}: {
  env: Env
  runId: string
  /** Which of its tables the lines are to be about. */
  table?: string
  title: string
  /** What to show when no line of the run was kept. */
  otherwise: string
  zone: string
  /** How often to look for new ones, in ms, where no page around it does. */
  every?: number
}) {
  const read = useRead(
    ['few-lines', env, runId, table],
    () => readFewLines(env, runId, table),
    true,
    { every },
  )
  const items = read.value?.items ?? []
  const many = new Set(items.map(({ source }) => source)).size > 1
  return (
    <Block
      title={title}
      flush
      aside={
        <Link to="/runs/$runId" params={{ runId }} search={{ env }} hash="log">
          All lines
        </Link>
      }
    >
      <div className="pb-1.5">
        {items.length ? (
          <LogLines
            label={title}
            zone={zone}
            lines={items.map((line) => ({
              key: line.number,
              at: line.at,
              level: line.level,
              text: line.text,
              from: many ? tableName(line.source) : undefined,
            }))}
          />
        ) : (
          <div className="px-3">
            <Ready read={read} lines={5}>
              {() => <Said>{otherwise}</Said>}
            </Ready>
          </div>
        )}
      </div>
    </Block>
  )
}
