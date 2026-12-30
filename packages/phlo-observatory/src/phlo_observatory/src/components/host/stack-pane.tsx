/** A stack, or a past move, beside the list: what it means, and the button that does it. */
import { ByAdmins } from '@/components/host/ask-block'
import { Bullets } from '@/components/host/change-dialog'
import { Button } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Block, BlockPair, PickHeader } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import { markOf } from '@/lib/marks'
import { differences, facts, obstacle, outcome } from '@/lib/moves'
import { moment, span } from '@/lib/time'
import { counted, number, sentence } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type { Stack, StackMove } from '@/lib/data/api/moves'

export function StackPane({
  here,
  stack,
  helperRuns,
  onMove,
  ...steps
}: Steps & {
  /** The stack of now, or none when phlo cannot tell. */
  here: Stack | undefined
  stack: Stack
  helperRuns: boolean
  /** Under which button to ask, if there is one. */
  onMove: (from?: Element) => void
}) {
  if (!here || here.name === stack.name)
    return (
      <>
        <PickHeader
          mark={<StateMark tone={here ? 'ok' : 'none'} />}
          title={sentence(stack.name)}
          {...steps}
        >
          {here ? 'This lakehouse is one now. ' : ''}
          {stack.who}.
        </PickHeader>
        <Block title="What it is made of">
          <Facts keyWidth={210} items={facts(stack)} />
        </Block>
      </>
    )
  const why = obstacle(stack)
  return (
    <>
      <PickHeader
        mark={<StateMark tone="none" />}
        title={sentence(stack.name)}
        {...steps}
        actions={
          <Button
            disabled={!helperRuns || why !== null}
            onClick={({ currentTarget }) => onMove(currentTarget)}
          >
            {`Move to a ${stack.name}`}
          </Button>
        }
      >
        {stack.who}. Your tables, what is loaded and your pipelines come with
        you.
      </PickHeader>
      {why ? (
        <Notice tone="bad" strip>
          {why}
        </Notice>
      ) : null}
      <SqlToChange stack={stack} />
      <Block title="What would be different" flush>
        <Differences here={here} stack={stack} />
      </Block>
      <WhatComes here={here} stack={stack} />
      <SqlToRead stack={stack} />
      <BlockPair>
        <Block title="How it goes">
          <p className="m-0 text-text-2">
            Everything is offline while the tables are copied. Each one is
            compared with the original afterwards. If a step does not work, phlo
            puts the project back as it was.
          </p>
        </Block>
        <Block title="If you change your mind">
          <p className="m-0 text-text-2">
            Go straight back, as long as nothing new has loaded. After that,
            move back and bring the new rows with you.
          </p>
        </Block>
      </BlockPair>
      <ByAdmins
        command={`phlo migrate stack ${stack.name}`}
        helperRuns={helperRuns}
        onRun={why === null ? () => onMove() : null}
      />
    </>
  )
}

function Differences({ here, stack }: { here: Stack; stack: Stack }) {
  return (
    <DataTable
      label="What would be different"
      frameless
      rows={differences(here, stack)}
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
          className: (row) => row.now === row.after && 'text-muted-foreground',
        },
      ]}
    />
  )
}

function WhatComes({ here, stack }: { here: Stack; stack: Stack }) {
  return (
    <BlockPair>
      <Block title="What comes with you">
        <Bullets
          points={[
            'Every table, every row and every view',
            'Which days are loaded, so that nothing loads twice',
            'Passwords and run logs',
          ]}
        />
      </Block>
      <Block title="What stays behind">
        <Bullets
          points={[
            'Older versions of each table. The old stack keeps them until you delete it.',
            ...(here.containers === stack.containers
              ? []
              : [
                  'Notes about problems, query history and the settings of these pages',
                ]),
          ]}
        />
      </Block>
    </BlockPair>
  )
}

function SqlToChange({ stack: { name, problems } }: { stack: Stack }) {
  const one = problems.length === 1
  return problems.length ? (
    <Notice tone="warn" strip className="flex flex-col gap-1.5">
      <span>
        {counted(problems.length, 'piece')} of SQL {one ? 'does' : 'do'} not
        work on a {name}. Change {one ? 'it' : 'them'} first, or right after the
        move.
      </span>
      <Bullets points={problems} />
    </Notice>
  ) : null
}

function SqlToRead({ stack: { name, to_look_at: doubts } }: { stack: Stack }) {
  return doubts.length ? (
    <Block title="SQL to read again">
      <p className="m-0 mb-1.5 text-text-2">
        It works on a {name}, but can give another answer, depending on the
        types of the columns.
      </p>
      <Bullets points={doubts} />
    </Block>
  ) : null
}

export function MovePane({
  move,
  zone,
  now,
  onBackTo,
  ...steps
}: Steps & {
  move: StackMove
  zone: string
  now: string
  onBackTo: (from: Element) => void
}) {
  const { source, target, started_at: start, finished_at: end } = move
  const { words, more, tone } = outcome(move)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markOf(tone)} />}
        title={`${sentence(source)} to ${target}`}
        {...steps}
        actions={
          move.can_undo ? (
            <Button
              variant="outline"
              onClick={({ currentTarget }) => onBackTo(currentTarget)}
            >
              Go back to the {source}
            </Button>
          ) : null
        }
      >
        {words}
      </PickHeader>
      <FactStrip
        items={[
          ['Started', moment(start, zone, now)],
          [
            'Took',
            end
              ? span((Date.parse(end) - Date.parse(start)) / 1000)
              : 'Not known',
          ],
          ['Tables', number(move.tables)],
          ['Rows', number(move.rows)],
        ]}
      />
      {more ? (
        <Block title="What phlo said">
          <p className="m-0 [overflow-wrap:anywhere] whitespace-pre-line">
            {more}
          </p>
        </Block>
      ) : null}
      {move.can_undo ? (
        <Block title="If you go back">
          <Bullets
            points={[
              `The project uses the ${source} again, with the tables it had when you moved.`,
              `If the ${target} has loaded something since, phlo refuses, so that you do not lose it.`,
            ]}
          />
        </Block>
      ) : null}
    </>
  )
}
