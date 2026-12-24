/** An exported file: what it is made from, where it goes and whether it got there. */
import { Link } from '@tanstack/react-router'
import { arrival, exportWords, placeWords } from '@/lib/exported'
import { loadsWords } from '@/lib/marks'
import { size } from '@/lib/table-facts'
import { moment, useTimeZone } from '@/lib/time'
import { number, tableName } from '@/lib/words'
import { LoadMarks } from '@/components/assets/parts'
import { CommandLine } from '@/components/activity/command-line'
import { Mono, toneText } from '@/components/phlo/status'
import { Button } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { Said } from '@/components/ui/notice'
import {
  Block,
  BlockPair,
  Line,
  Lines,
  PickHeader,
} from '@/components/ui/split'
import type { ApiAssetDetail, Exported } from '@/lib/data/api/assets'
import type { TableAbout } from '@/lib/data/api/tables'
import type { Env } from '@/lib/data/types'

type Props = {
  asset: Pick<ApiAssetDetail, 'id'>
  exported: Exported
  about: TableAbout
  env: Env
  /** Beside the list: shows a table there. */
  onOpen?: (id: string) => void
}

/** The tables it is made from, each a way to that table. */
function MadeFrom({
  exported,
  env,
  onOpen,
}: Pick<Props, 'exported' | 'env' | 'onOpen'>) {
  if (!exported.made_from.length)
    return <Said>Its code doesn’t say which tables it reads.</Said>
  return (
    <Lines label="Made from">
      {exported.made_from.map(({ relation, asset_id: asset }) => {
        const name = relation ?? tableName(asset ?? '')
        return (
          <Line key={`${relation}:${asset}`}>
            {asset === null ? (
              <Mono>{name}</Mono>
            ) : onOpen ? (
              <Button
                variant="link"
                onClick={() => onOpen(asset)}
                className="max-w-full font-mono text-[12.5px]"
              >
                <span className="truncate">{name}</span>
              </Button>
            ) : (
              <Link
                to="/assets/$assetId"
                params={{ assetId: asset }}
                search={{ env }}
                className="font-mono text-[12.5px]"
              >
                {name}
              </Link>
            )}
          </Line>
        )
      })}
    </Lines>
  )
}

/** Each place it goes to, and the address it was put at. */
function GoesTo({ exported }: Pick<Props, 'exported'>) {
  const { goes_to: places, kept_in: kept, state } = exported
  return (
    <div className="flex flex-col gap-1.5">
      {places.length ? (
        <Facts
          keyWidth={128}
          items={places.map(({ name, location, error }) => [
            <Mono key="name">{name}</Mono>,
            location ? (
              <Mono key="location" className="break-all">
                {placeWords(location)}
              </Mono>
            ) : error ? (
              <span key="error" className="text-bad-text break-words">
                {error}
              </span>
            ) : (
              <span key="none" className="text-text-3">
                {state === 'never'
                  ? 'Nothing was sent there yet'
                  : state === 'written'
                    ? 'It was not sent there'
                    : 'phlo.yaml has the address'}
              </span>
            ),
          ])}
        />
      ) : (
        <Said>
          It is not sent anywhere. To send it, name a destination for it in{' '}
          <Mono>phlo.yaml</Mono>.
        </Said>
      )}
      {kept ? (
        <Said>
          {places.length ? 'Every version is also kept in ' : 'It is in '}
          <Mono className="break-all">{kept}</Mono>
          {places.length ? '.' : ', with every version before it.'}
        </Said>
      ) : null}
    </div>
  )
}

function Files({ exported: { files } }: Pick<Props, 'exported'>) {
  return (
    <Lines label="Files">
      {files.map(({ name, path, size_bytes: bytes }) => (
        <Line key={name} aside={bytes === null ? null : size(bytes)}>
          <Mono title={path}>{path}</Mono>
        </Line>
      ))}
    </Lines>
  )
}

/** There is a finished file that can be sent, whether or not the last one arrived. */
const resends = new Set<Exported['state']>(['delivered', 'written', 'failed'])

/** The command that sends the last one, once there is one and a place for it. */
function SendAgain({ asset, exported }: Pick<Props, 'asset' | 'exported'>) {
  if (!exported.goes_to.length || !resends.has(exported.state)) return null
  const arrived = exported.state === 'delivered'
  return (
    <Block title={arrived ? 'Send the last one again' : 'Send the last one'}>
      <CommandLine command={`phlo exports deliver ${asset.id}`} />
      {arrived ? null : (
        <Said>
          The terminal says how that went. This page goes on showing what the
          last run did.
        </Said>
      )}
    </Block>
  )
}

/** How it is doing and where it goes: on its own page, and beside the list. */
export function ExportedOverview({
  asset,
  exported,
  about,
  env,
  onOpen,
}: Props) {
  const zone = useTimeZone()
  const now = about.observed_at
  const fact = arrival(about, exported, zone, now)
  const { stopped_by: stop, next_at: next } = about
  const { files, goes_to: places } = exported
  const total = files.reduce((sum, file) => sum + (file.size_bytes ?? 0), 0)
  return (
    <>
      {/* Beside the list, the name of the file has this line below it already. */}
      {onOpen ? null : (
        <PickHeader
          title={
            files.length === 1
              ? 'An exported file'
              : `${number(files.length)} exported files`
          }
        >
          {exportWords(exported)}
        </PickHeader>
      )}
      <FactStrip
        items={[
          [
            places.length ? 'Did it arrive?' : 'Is it there?',
            <span
              key="fact"
              className={fact.tone === 'ok' ? '' : toneText[fact.tone]}
              title={fact.more}
            >
              {fact.words}
            </span>,
          ],
          [
            'Next time',
            next ? moment(next, zone, now) : 'When someone runs it',
          ],
          [
            'Goes to',
            places.map(({ name }) => name).join(', ') || 'Stays in the project',
          ],
          ['Size', total ? size(total) : 'Not known'],
        ]}
      />
      {stop ? (
        <p className="m-0 border-b border-line px-3 py-1.5 text-[13px]">
          {fact.more}. Why:{' '}
          <Link
            to="/runs/causes/$causeId"
            params={{ causeId: stop.reason_id }}
            search={{ env }}
          >
            {stop.title}
          </Link>
        </p>
      ) : fact.tone === 'warn' || fact.tone === 'bad' ? (
        <Said tone={fact.tone} className="border-b border-line px-3 py-1.5">
          {fact.more}.
        </Said>
      ) : null}
      <Block title="Where it goes">
        <GoesTo exported={exported} />
      </Block>
      <BlockPair>
        <Block title="Made from">
          <MadeFrom exported={exported} env={env} onOpen={onOpen} />
        </Block>
        <Block title={files.length === 1 ? 'The file' : 'The files'}>
          <Files exported={exported} />
        </Block>
      </BlockPair>
      <Block title="The last 24 times">
        <div className="flex flex-col gap-2 pt-1">
          <LoadMarks table={about.table} zone={zone} now={now} />
          <Said>{loadsWords(about.table.loads, zone, now, 'file')}</Said>
        </div>
      </Block>
      <SendAgain asset={asset} exported={exported} />
    </>
  )
}
