/** One backup: whether it is whole, and what going back to it means. */
import { CommandLine } from '@/components/activity/command-line'
import { Bullets } from '@/components/host/change-dialog'
import { Button } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Notice } from '@/components/ui/notice'
import { Block, BlockPair, PickHeader } from '@/components/ui/split'
import { becomes, standing, taken, why } from '@/lib/backups'
import { markOf } from '@/lib/marks'
import { memory } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type { BackupAsk } from '@/components/host/backup-changes'
import type { Backup } from '@/lib/data/api/backups'

export function BackupPane({
  backup,
  zone,
  now,
  onAsk,
  ...steps
}: Steps & {
  backup: Backup
  zone: string
  now: string
  onAsk: (ask: BackupAsk) => void
}) {
  const { words, tone } = standing(backup, zone, now)
  const when = taken(backup, zone, now)
  const { readable, checked } = backup
  const usable = readable && checked?.ok !== false
  return (
    <>
      <PickHeader
        mark={<StateMark tone={markOf(tone)} />}
        title={when}
        {...steps}
        actions={
          readable ? (
            <>
              <Button
                variant="outline"
                onClick={({ currentTarget: from }) =>
                  onAsk({ what: 'check', backup, from })
                }
              >
                Check
              </Button>
              {usable ? (
                <>
                  {backup.tables?.length === 0 ? null : (
                    <Button
                      variant="outline"
                      onClick={() => onAsk({ what: 'table', backup })}
                    >
                      Get one table
                    </Button>
                  )}
                  <Button
                    variant="outline"
                    onClick={() => onAsk({ what: 'restore', backup })}
                  >
                    Go back
                  </Button>
                </>
              ) : null}
            </>
          ) : null
        }
      >
        {why(backup.reason)}
      </PickHeader>
      {usable ? null : (
        <Notice tone="bad" strip>
          {checked?.problems[0] ?? 'Its files cannot be read.'} You cannot go
          back to it.
        </Notice>
      )}
      <FactStrip
        items={[
          ['Checked', words],
          [
            'Size',
            backup.size_bytes ? memory(backup.size_bytes, null) : 'Not known',
          ],
          ...(backup.tables
            ? [['Tables', String(backup.tables.length)] as [string, string]]
            : []),
          ['Made by', `phlo ${backup.phlo_version ?? ''}`],
          ['Made', when],
        ]}
      />
      {usable ? (
        <BlockPair>
          <Block title="If you go back">
            <Bullets
              points={[
                ...becomes(backup),
                'You lose what was loaded or changed since.',
                'Everything stops while it goes on, these pages too.',
              ]}
            />
          </Block>
          <Block title="What stays the same">
            <Bullets
              points={[
                'Models and pipelines. Those go back with git.',
                'The backups you have.',
              ]}
            />
          </Block>
        </BlockPair>
      ) : null}
      <Block title="From a terminal">
        <Facts
          className="mb-2"
          items={[['Name', <code key="name">{backup.backup_id}</code>]]}
        />
        <CommandLine
          command={`phlo backup verify ${backup.backup_id}`}
          onRun={readable ? () => onAsk({ what: 'check', backup }) : null}
        />
      </Block>
    </>
  )
}
