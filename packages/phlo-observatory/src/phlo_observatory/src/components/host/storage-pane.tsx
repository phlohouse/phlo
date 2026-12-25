/** What one table takes up, or one other thing on the disk, and what can be done about it. */
import { Link } from '@tanstack/react-router'
import { CommandLine } from '@/components/activity/command-line'
import { Bullets } from '@/components/host/change-dialog'
import { Bars } from '@/components/ui/bars'
import { Button } from '@/components/ui/button'
import { FactStrip } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Block, BlockPair, PickHeader } from '@/components/ui/split'
import { aboutPlace, isUntidy, whole } from '@/lib/storage'
import { size } from '@/lib/table-facts'
import { counted, number } from '@/lib/words'
import type { Steps } from '@/components/activity/cause'
import type { Lake } from '@/lib/storage'
import type { Place, TableSize } from '@/lib/data/api/storage'
import type { Env } from '@/lib/data/types'

const unknown = 'Not known'
const said = (bytes: number | null) => (bytes === null ? unknown : size(bytes))

export function TablePane({
  env,
  table,
  lake,
  helperRuns,
  onTidy,
  ...steps
}: Steps & {
  env: Env
  table: TableSize
  lake: Lake
  helperRuns: boolean
  onTidy: () => void
}) {
  const { bytes, files, old_bytes: old, notes_bytes: notes } = table
  const parts = [
    { name: 'The rows now', bytes },
    { name: 'Old versions', bytes: old },
    { name: 'Notes about it', bytes: notes },
  ].filter((part) => part.bytes !== null)
  return (
    <>
      <PickHeader
        mark={<StateMark tone={isUntidy(table) ? 'warn' : 'ok'} />}
        title={table.table}
        code
        {...steps}
        actions={
          <>
            <Button
              variant="outline"
              nativeButton={false}
              render={
                <Link
                  to="/assets"
                  search={{ env, q: table.table.split('.').at(-1) }}
                />
              }
            >
              Find it in Tables
            </Button>
            <Button variant="outline" disabled={!helperRuns} onClick={onTidy}>
              Tidy it
            </Button>
          </>
        }
      >
        {why(table)}
      </PickHeader>
      <FactStrip
        items={[
          ['In all', whole(table) ? size(whole(table)) : 'No files of its own'],
          ['Old versions', said(old)],
          ['Files', number(files)],
          ['Average file', files ? size(bytes / files) : 'None'],
        ]}
      />
      <Block title="Where the space goes">
        <Bars
          label="Where the space goes"
          rows={parts}
          name="name"
          value="bytes"
          says={size}
        />
      </Block>
      <BlockPair>
        <Block title="What tidying does">
          <Bullets
            points={[
              'It joins small files into larger ones, so questions are answered faster.',
              `It deletes old versions. Of those here, ${upTo(table)} is older than ${counted(lake.keep_days, 'day')}.`,
            ]}
          />
        </Block>
        <Block title="Why there are old versions">
          <p className="m-0 text-text-2">
            Every load leaves the version before it, so that you can look at it
            again or go back.
            {lake.one_history
              ? ' All tables here share one history, so their old versions go together.'
              : ''}
          </p>
        </Block>
      </BlockPair>
    </>
  )
}

const upTo = ({ freeable_bytes: gone }: TableSize) =>
  gone === null ? 'an unknown part' : gone ? `at most ${size(gone)}` : 'nothing'

function why(table: TableSize) {
  if (table.small_files)
    return `${counted(table.files, 'small file')} make it slower to read than it has to be.`
  if (isUntidy(table)) return 'Its old versions take space you can have back.'
  return 'There is nothing to gain from tidying it now.'
}

export function PlacePane({ place, ...steps }: Steps & { place: Place }) {
  const { title, kind, bytes, parts, command, unused_bytes: unused } = place
  return (
    <>
      <PickHeader mark={<StateMark tone="none" />} title={title} {...steps}>
        {aboutPlace(place)}
      </PickHeader>
      {kind === 'computer' ? (
        <>
          <FactStrip
            items={[
              ['In all', size(bytes)],
              ['Not used now', size(unused ?? 0)],
            ]}
          />
          <Block title="To get the unused part back">
            <p className="m-0 mb-2 text-text-2">
              Other projects on this computer share this, so phlo leaves it
              alone until someone asks. This deletes what none of them uses now:
            </p>
            {command ? <CommandLine command={command} /> : null}
          </Block>
        </>
      ) : (
        <Block title="Where it is">
          <Bars
            label="Where it is"
            rows={parts}
            name="name"
            value="bytes"
            says={size}
          />
        </Block>
      )}
      {kind === 'backups' ? (
        <Block title="To keep fewer">
          <p className="m-0 text-text-2">
            Say on the <Link to="/backups">Backups page</Link> for how long each
            is kept.
          </p>
        </Block>
      ) : null}
      {kind === 'leftover' ? (
        <Block title="If you do not need it">
          <p className="m-0 mb-2 text-text-2">
            A tool that was removed leaves its data, so that it is there when
            you add it again. This deletes it for good:
          </p>
          {command ? <CommandLine command={command} /> : null}
        </Block>
      ) : null}
    </>
  )
}
