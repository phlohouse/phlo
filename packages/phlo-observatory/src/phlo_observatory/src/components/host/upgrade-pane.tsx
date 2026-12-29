/** An upgrade beside the list: the one that can start now, or how a past one went. */
import { ByAdmins } from '@/components/host/ask-block'
import { Bullets } from '@/components/host/change-dialog'
import { FileChanges } from '@/components/host/file-changes'
import { PointList } from '@/components/host/points'
import { WhatsNewBlock } from '@/components/host/whats-new'
import { Button } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { Fold } from '@/components/ui/fold'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Block, BlockPair, PickHeader } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import { markOf } from '@/lib/marks'
import { span, whenWords } from '@/lib/time'
import {
  imagePoints,
  newerWords,
  outcome,
  warnings,
  when,
} from '@/lib/upgrades'
import { counted } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type {
  Move,
  NewerPackages,
  Upgrade,
  UpgradePlan,
} from '@/lib/data/api/upgrades'

const steps = [
  'Count the rows of every table, and make a full backup.',
  'Stop the services and put the new version in. These pages go away for a while.',
  'Start everything again, and count every table once more.',
]

export function PlanPane({
  plan,
  zone,
  now,
  disabled,
  helperRuns,
  onStart,
  ...around
}: Steps & {
  plan: UpgradePlan
  zone: string
  now: string
  disabled: boolean
  helperRuns: boolean
  onStart: (from?: Element) => void
}) {
  const blocked = plan.blockers.length > 0
  const { title, more } = newerWords(plan)
  return (
    <>
      <PickHeader
        mark={<StateMark tone="now" />}
        title={title}
        {...around}
        actions={
          <Button
            disabled={disabled || blocked}
            onClick={({ currentTarget }) => onStart(currentTarget)}
          >
            Upgrade to {plan.to}
          </Button>
        }
      >
        {more} This lakehouse runs {plan.from}. Nothing has changed yet. Checked{' '}
        {whenWords(plan.created_at, zone, now)}.
      </PickHeader>
      {blocked ? (
        <Notice tone="bad" strip className="flex flex-col gap-2">
          <span>This has to be sorted out first. Then check again.</span>
          <Bullets points={plan.blockers} />
        </Notice>
      ) : null}
      {warnings(plan).map((warning) => (
        <Notice key={warning} tone="warn" strip>
          {warning}
        </Notice>
      ))}
      {plan.whats_new ? <WhatsNewBlock notes={plan.whats_new} /> : null}
      <Changes plan={plan} />
      <BlockPair>
        <Block title="How it goes">
          <ol className="m-0 flex list-decimal flex-col gap-1 pl-4">
            {steps.map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
          <p className="m-0 mt-2 text-text-2">
            If a step does not work, phlo puts {plan.from} back by itself, with
            the data as it was.
          </p>
        </Block>
        <Block title="What stays the same">
          <Bullets
            points={[
              'Your tables, and who can see what in them.',
              'Your models and pipelines.',
              'Your passwords.',
            ]}
          />
        </Block>
      </BlockPair>
      <ByAdmins
        command={`phlo upgrade apply ${plan.token}`}
        helperRuns={helperRuns}
        onRun={disabled || blocked ? null : () => onStart()}
      />
    </>
  )
}

/** The newer packages of a lakehouse without containers, with what is new in them. */
export function NewerPane({
  newer,
  zone,
  now,
  disabled,
  helperRuns,
  onStart,
}: {
  newer: NewerPackages
  zone: string
  now: string
  disabled: boolean
  helperRuns: boolean
  onStart: (from?: Element) => void
}) {
  const { title, more } = newerWords(newer)
  return (
    <>
      <PickHeader
        mark={<StateMark tone="now" />}
        title={title}
        actions={
          <Button
            disabled={disabled}
            onClick={({ currentTarget }) => onStart(currentTarget)}
          >
            Upgrade
          </Button>
        }
      >
        {more} Nothing is installed yet. Checked{' '}
        {whenWords(newer.created_at, zone, now)}.
      </PickHeader>
      {newer.whats_new ? <WhatsNewBlock notes={newer.whats_new} /> : null}
      <Block title="What will change">
        <Fold title={counted(newer.packages.length, 'newer package')}>
          <Moves label="Packages" moves={newer.packages} />
        </Fold>
      </Block>
      <ByAdmins
        command={`phlo upgrade packages ${newer.token}`}
        helperRuns={helperRuns}
        onRun={disabled ? null : () => onStart()}
      />
    </>
  )
}

export function UpgradePane({
  upgrade,
  zone,
  now,
  onBackTo,
  ...around
}: Steps & {
  upgrade: Upgrade
  zone: string
  now: string
  onBackTo: (from: Element) => void
}) {
  const { from, to, started_at: start, finished_at: end } = upgrade
  const { words, more, tone } = outcome(upgrade)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markOf(tone)} />}
        title={`${from} to ${to}`}
        {...around}
        actions={
          upgrade.can_go_back ? (
            <Button
              variant="outline"
              onClick={({ currentTarget }) => onBackTo(currentTarget)}
            >
              Go back to {from}
            </Button>
          ) : null
        }
      >
        {words}
      </PickHeader>
      <FactStrip
        items={[
          ['Started', when(upgrade, zone, now)],
          [
            'Took',
            start && end
              ? span((Date.parse(end) - Date.parse(start)) / 1000)
              : 'Not known',
          ],
          ['Tables checked', upgrade.tables_checked ?? 'None'],
          ['Its backup', upgrade.backup_id ?? 'None'],
        ]}
      />
      {more ? (
        <Block title="What phlo said">
          <p className="m-0 [overflow-wrap:anywhere] whitespace-pre-line">
            {more}
          </p>
        </Block>
      ) : null}
      {upgrade.can_go_back ? (
        <Block title="If you go back">
          <Bullets
            points={[
              `phlo ${from} comes back, with the settings of then.`,
              'The data goes back to that moment too. You lose what was loaded or changed since.',
            ]}
          />
        </Block>
      ) : null}
    </>
  )
}

function Changes({ plan }: { plan: UpgradePlan }) {
  const { packages, records, settings, files } = plan
  return (
    <Block title="What will change">
      <div className="flex flex-col gap-0.5">
        <PointList
          points={[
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
          ]}
        />
        <Fold title={`${counted(packages.length, 'package')} of phlo`}>
          <Moves label="Packages" moves={packages} />
        </Fold>
        <FileChanges
          files={settings}
          title={(changed) => `A newer format for the settings in ${changed}`}
        />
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
      </div>
    </Block>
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
