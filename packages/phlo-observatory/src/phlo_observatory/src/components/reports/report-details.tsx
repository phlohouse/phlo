/** What there is to know about a report beside its page: who it is for, its builds and its tables. */
import { Link } from '@tanstack/react-router'
import { Mono } from '@/components/phlo/status'
import { Facts } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import {
  Block,
  ClosePane,
  Line,
  Lines,
  PickHeader,
  PickLine,
  PickLines,
} from '@/components/ui/split'
import { StateMark } from '@/components/ui/marks'
import { describeCron } from '@/lib/notebook'
import { forWhom, typed } from '@/lib/reports'
import { moment, useTimeZone } from '@/lib/time'
import type { Fact } from '@/components/ui/facts'
import type { Report, ReportSettings } from '@/lib/data/api/reports'
import type { TableAbout } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

const settingFacts = (
  { readers, editors, cron, deliver_to: places, pdf }: ReportSettings,
  next: string | null,
): Array<Fact> => [
  ['Can open it', forWhom(readers)],
  ['Can change it', forWhom(editors)],
  [
    'Updated',
    `${cron ? describeCron(cron) : 'Each time its tables load'}${next ? `, next ${next}` : ''}`,
  ],
  ['Goes to', places.length ? places.join(', ') : 'Stays here'],
  ['PDF', pdf ? 'Made with each build' : 'Made when someone asks for it'],
]

export function ReportDetails({
  report,
  about,
  shown,
  env,
  now,
  onPick,
  onClose,
}: {
  report: Report
  /** How its builds go. Only for those who may change it. */
  about: TableAbout | null
  /** The build on the screen. */
  shown: string | undefined
  env: Env
  now: string
  onPick: (build: string | undefined) => void
  onClose: () => void
}) {
  const zone = useTimeZone()
  const { summary, settings, builds, asset } = report
  const next = about?.next_at ? moment(about.next_at, zone, now) : null
  const parameters = Object.entries(report.parameters)
  return (
    <>
      <PickHeader
        title="About this report"
        onBack={onClose}
        backTo="report"
        actions={<ClosePane onClose={onClose} />}
      >
        {summary.author ? `By ${summary.author}` : 'Nobody saved it here yet'}
        {report.saved_by && report.saved_by !== summary.author
          ? `, last changed by ${report.saved_by}`
          : ''}
      </PickHeader>
      {settings ? (
        <Block title="Who, when and where">
          <Facts items={settingFacts(settings, next)} />
        </Block>
      ) : null}
      {summary.tables.length ? (
        <Block title="Reads">
          <Lines label="Tables that it reads">
            {summary.tables.map((table) => (
              <Line key={table}>
                <Link
                  to="/assets/$assetId"
                  params={{ assetId: table }}
                  search={{ env }}
                  className="font-mono text-[12.5px]"
                >
                  {table}
                </Link>
              </Line>
            ))}
          </Lines>
        </Block>
      ) : null}
      {parameters.length ? (
        <Block title="Built with">
          <Facts
            items={parameters.map(([name, value]) => [
              <Mono key="name">{name}</Mono>,
              typed(value) || 'Nothing',
            ])}
          />
        </Block>
      ) : null}
      <Block title="Builds" flush>
        {builds.length ? (
          <PickLines label="Builds">
            {builds.map((build) => (
              <PickLine
                key={build.id}
                mark={<StateMark tone="ok" />}
                title={moment(build.built_at, zone, now)}
                picked={build.id === shown}
                onPick={() => onPick(build.current ? undefined : build.id)}
              >
                {build.built_as
                  ? `With what ${build.built_as} may see`
                  : 'With every access rule applied'}
                {build.pdf ? ', and a PDF' : ''}
              </PickLine>
            ))}
          </PickLines>
        ) : (
          <Said className="px-3 pb-2.5">There is none yet.</Said>
        )}
      </Block>
      {summary.can_edit ? (
        <Block title="Behind it">
          <Facts
            items={[
              ['File', <Mono key="file">reports/{summary.name}.md</Mono>],
              [
                'Built by',
                <Link
                  key="asset"
                  to="/assets/$assetId"
                  params={{ assetId: asset }}
                  search={{ env }}
                  className="font-mono text-[12.5px]"
                >
                  {asset}
                </Link>,
              ],
            ]}
          />
        </Block>
      ) : null}
    </>
  )
}
