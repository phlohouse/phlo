/** An upgrade before it is made: how it goes, what it changes and what to know first. */
import { TextDiff } from '@/components/phlo/text-diff'
import { Panel } from '@/components/activity/panel'
import { Bullets } from '@/components/host/change-dialog'
import { Dot } from '@/components/phlo/status'
import { Fold } from '@/components/ui/fold'
import { Heading } from '@/components/ui/heading'
import { Notice } from '@/components/ui/notice'
import { DataTable } from '@/components/ui/table'
import { imagePoints } from '@/lib/upgrades'
import { counted } from '@/lib/words'
import type { Point } from '@/lib/upgrades'
import type { Move, UpgradePlan } from '@/lib/data/api/upgrades'

const steps = [
  'Count the rows of every table, and make a full backup.',
  'Stop the services and put the new version in. These pages go away for a while.',
  'Start everything again, and count every table once more.',
]

export function PlanDetails({ plan }: { plan: UpgradePlan }) {
  return (
    <>
      {plan.blockers.length ? (
        <Notice tone="bad" className="flex flex-col gap-2">
          <span>This has to be sorted out first. Then look again.</span>
          <Bullets points={plan.blockers} />
        </Notice>
      ) : null}
      <Panel className="flex flex-col gap-3 p-5">
        <Heading level={2}>How it goes</Heading>
        <ol className="m-0 flex list-decimal flex-col gap-1.5 pl-5 text-[13px]">
          {steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        <p className="m-0 text-[13px] text-text-2">
          If a step does not work, phlo puts {plan.from} back by itself, with
          the data as it was.
        </p>
      </Panel>
      <Changes plan={plan} />
      <Panel className="flex flex-col gap-3 p-5">
        <Heading level={2}>What stays the same</Heading>
        <Bullets
          points={[
            'Your tables, and who can see what in them.',
            'Your models and pipelines.',
            'Your passwords.',
          ]}
        />
      </Panel>
    </>
  )
}

function Changes({ plan }: { plan: UpgradePlan }) {
  const { packages, records, settings, files } = plan
  const points: Array<Point> = [
    ...imagePoints(plan),
    ...(records.length
      ? [
          {
            key: 'records',
            words: `${counted(records.length, 'update')} to phlo’s own records`,
            more: 'Such as the run history. Your tables are not touched.',
          },
        ]
      : []),
  ]
  return (
    <Panel className="flex flex-col gap-3 p-5">
      <Heading level={2}>What will change</Heading>
      <Fold title={`${counted(packages.length, 'package')} of phlo`}>
        <Moves label="Packages" moves={packages} />
      </Fold>
      {points.map(({ key, words, more }) => (
        <div key={key} className="flex items-baseline gap-2.5 text-[13px]">
          <Dot tone="info" />
          <span className="min-w-0">
            {words}
            {more ? (
              <span className="block text-[12.5px] text-muted-foreground">
                {more}
              </span>
            ) : null}
          </span>
        </div>
      ))}
      {settings ? (
        <Fold title="phlo.yaml is written in a newer format">
          <TextDiff
            path="phlo.yaml"
            before={settings.before}
            content={settings.after}
          />
        </Fold>
      ) : null}
      {files.length ? (
        <Fold
          title={`${counted(files.length, 'file')} that phlo makes for the services`}
        >
          <ul className="m-0 flex list-none flex-col gap-1 p-0 font-mono text-[12px]">
            {files.map(({ path }) => (
              <li key={path} className="[overflow-wrap:anywhere]">
                {path}
              </li>
            ))}
          </ul>
        </Fold>
      ) : null}
    </Panel>
  )
}

function Moves({ label, moves }: { label: string; moves: Array<Move> }) {
  return (
    <DataTable
      label={label}
      rows={moves}
      rowKey={(move) => move.name}
      columns={[
        {
          key: 'name',
          head: 'Name',
          kind: 'code',
          heads: true,
          cell: (move) => move.name,
        },
        {
          key: 'before',
          head: 'Now',
          kind: 'code',
          width: '130px',
          cell: (move) => move.before ?? 'not there',
        },
        {
          key: 'after',
          head: 'After',
          kind: 'code',
          width: '130px',
          cell: (move) => move.after ?? 'gone',
        },
      ]}
    />
  )
}
