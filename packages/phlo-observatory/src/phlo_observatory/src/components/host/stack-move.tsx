/** Moving to another stack, and going back to the one before. */
import { Panel } from '@/components/activity/panel'
import { Bullets, HostChangeDialog } from '@/components/host/change-dialog'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
import { DataTable } from '@/components/ui/table'
import { differences } from '@/lib/moves'
import { counted } from '@/lib/words'
import type { HostChange } from '@/components/host/change-dialog'
import type { Stack, StackMove } from '@/lib/data/api/moves'
import type { Env } from '@/lib/data/types'

export type MoveAsk =
  { what: 'go'; to: Stack } | { what: 'back'; move: StackMove }

export function MoveDialog({
  ask,
  ...common
}: {
  ask: MoveAsk
  env: Env
  helperRuns: boolean
  onClose: () => void
  onDone: () => void
}) {
  const change = ask.what === 'go' ? go(ask.to) : back(ask.move)
  return <HostChangeDialog change={change} {...common} />
}

function go({ name, problems, has_old_tables: replace }: Stack): HostChange {
  const anyway = problems.length > 0
  const accepted = [replace && ' --replace', anyway && ' --ignore-sql']
  return {
    kind: 'moves.go',
    details: { to: name, replace, ignore_sql: anyway },
    title: `Move to a ${name}`,
    changes: [
      'Everything stops while the tables are copied, these pages too. A run that is going on now is cut off.',
      `Every table is copied to the ${name}, read back, and compared with the original.`,
      ...(replace
        ? [`The tables that the ${name} still has from before are replaced.`]
        : []),
      ...(anyway
        ? [
            `${counted(problems.length, 'piece')} of SQL will not work until someone changes ${problems.length === 1 ? 'it' : 'them'}.`,
          ]
        : []),
      'If a step does not work, phlo puts the project back as it was.',
    ],
    stays: [
      'The tables you have now. They are only read, and kept.',
      'Which days are loaded, so that nothing loads twice.',
      'Your pipelines, models, passwords and run logs.',
    ],
    command: `phlo migrate stack ${name}${accepted.filter(Boolean).join('')}`,
    action: 'Move now',
    doing: 'Moving',
    done: `This lakehouse is a ${name} now. Every table has the rows it had.`,
  }
}

const back = ({ source, target }: StackMove): HostChange => ({
  kind: 'moves.undo',
  details: {},
  title: `Go back to the ${source}`,
  changes: [
    `The project uses the ${source} again, with the tables it had when you moved.`,
    'Everything stops for some minutes, these pages too.',
    `If the ${target} has loaded something since, phlo refuses, so that you do not lose it.`,
  ],
  stays: ['Your pipelines, models and passwords.'],
  command: 'phlo migrate stack --undo',
  action: 'Go back',
  doing: 'Going back',
  done: `This lakehouse is a ${source} again.`,
})

/** What is not the same there, and the SQL that has to change for it. */
export function MoveDetails({ now, after }: { now: Stack; after: Stack }) {
  const { problems, to_look_at: doubts, name } = after
  return (
    <>
      <section className="flex min-w-0 flex-col gap-2.5">
        <Heading level={2}>What would be different</Heading>
        <DataTable
          label="What would be different"
          rows={differences(now, after)}
          rowKey={({ what }) => what}
          columns={[
            {
              key: 'what',
              head: <span className="sr-only">Part</span>,
              heads: true,
              cell: ({ what }) => what,
            },
            { key: 'now', head: 'Now', cell: (row) => row.now },
            {
              key: 'after',
              head: 'After',
              cell: (row) => row.after,
              className: (row) =>
                row.now === row.after && 'text-muted-foreground',
            },
          ]}
        />
      </section>
      {problems.length ? (
        <Notice tone="warn" className="flex flex-col gap-2">
          <span>
            {counted(problems.length, 'piece')} of SQL{' '}
            {problems.length === 1 ? 'does' : 'do'} not work on a {name}. Change{' '}
            {problems.length === 1 ? 'it' : 'them'} first, or right after the
            move.
          </span>
          <Bullets points={problems} />
        </Notice>
      ) : null}
      {doubts.length ? (
        <Panel className="flex flex-col gap-3 p-5">
          <Heading level={2}>SQL to read again</Heading>
          <p className="m-0 text-[13px] text-text-2">
            It works on a {name}, but can give another answer, depending on the
            types of the columns.
          </p>
          <Bullets points={doubts} />
        </Panel>
      ) : null}
    </>
  )
}
