/** Upgrading phlo, and going back to the release before. */
import { StartChange } from '@/components/host/start-change'
import { dayAndClock } from '@/lib/time'
import { plain } from '@/lib/upgrades'
import { counted } from '@/lib/words'
import type { Change } from '@/components/host/change-dialog'
import type {
  NewerPackages,
  Upgrade,
  UpgradePlan,
} from '@/lib/data/api/upgrades'
import type { Env } from '@/lib/data/types'

export type UpgradeAsk = (
  | { what: 'apply'; plan: UpgradePlan }
  | { what: 'back'; upgrade: Upgrade }
  | { what: 'packages'; newer: NewerPackages }
) & { from?: Element }

export function UpgradeDialog({
  ask,
  zone,
  ...common
}: {
  ask: UpgradeAsk
  zone: string
  env: Env
  helperRuns: boolean
  onClose: () => void
}) {
  const change =
    ask.what === 'apply'
      ? apply(ask.plan)
      : ask.what === 'back'
        ? back(ask.upgrade, zone)
        : packages(ask.newer)
  return <StartChange change={change} from={ask.from} {...common} />
}

const apply = ({
  token,
  from,
  to,
  packages,
  services,
}: UpgradePlan): Change => ({
  kind: 'upgrades.apply',
  details: { token, to: plain(to) },
  title: `Upgrade phlo to ${to}`,
  changes: [
    `${counted(packages.length, 'package')} and the services made from them move to the new version.`,
    services.length
      ? 'Everything stops for some minutes, these pages too. A run that is going on now is cut off.'
      : 'The services are stopped now, and stay stopped.',
    `If a step does not work, phlo puts ${from} back by itself, with the data as it was.`,
  ],
  stays: ['Your tables: every one is counted before and after.'],
  command: `phlo upgrade apply ${token}`,
  action: 'Upgrade now',
})

const packages = ({ token, to, packages: moves }: NewerPackages): Change => ({
  kind: 'upgrades.packages',
  details: { token, to: plain(to) },
  title: 'Upgrade phlo',
  changes: [
    `phlo makes a backup, installs ${counted(moves.length, 'newer package')}, and starts the services with them.`,
    'Everything stops for a minute or so, these pages too. A run that is going on now is cut off.',
    'If a step does not work, phlo puts the packages of before back.',
  ],
  stays: ['Your tables, and who can see what in them.'],
  command: `phlo upgrade packages ${token}`,
  action: 'Upgrade now',
})

function back({ token, from, started_at: at }: Upgrade, zone: string): Change {
  const then = at ? dayAndClock(at, zone) : 'the upgrade began'
  return {
    kind: 'upgrades.rollback',
    details: { token, to: plain(from) },
    title: `Go back to phlo ${from}`,
    changes: [
      `phlo ${from} comes back, with the settings of then.`,
      `The data goes back to ${then} too. You lose what was loaded or changed since.`,
      'Everything stops for some minutes, these pages too.',
    ],
    stays: ['Files you keep in git, such as models and pipelines.'],
    command: `phlo upgrade rollback ${token} --confirm ${token}`,
    action: `Go back to ${from}`,
  }
}
