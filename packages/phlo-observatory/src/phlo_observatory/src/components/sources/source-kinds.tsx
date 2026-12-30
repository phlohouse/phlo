/** The kinds of source that the installed ingestion packages can add. Nothing is hard-coded. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { DatabaseIcon, FileIcon } from 'lucide-react'
import { InstalledExtensions, addedPage } from '@/lib/added-pages'
import { CommandLine } from '@/components/activity/command-line'
import { Said } from '@/components/ui/notice'
import { Button } from '@/components/ui/button'
import {
  Block,
  ListPad,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import { SourceKindForm } from './source-kind-form'
import type { SourceKind } from '@/lib/data/api/sources'

type KindsRead =
  | { state: 'available'; data: { items: Array<SourceKind> } }
  | { state: 'unavailable'; error: string }

/** Where the packages are that add more kinds to this list. */
const MoreKinds = () => (
  <>
    More ways to load data, such as Files, Sling and Fivetran, are under{' '}
    <Link
      to="/tools"
      search={(before) => ({ env: before.env })}
      className="underline"
    >
      Tools
    </Link>
    .
  </>
)

const whatNext: Partial<Record<string, string>> = {
  'csv-table':
    'You choose a file, look at its columns, and phlo makes a table of it.',
  'file-upload':
    'You choose a file and look at its columns. phlo makes a table of it on a branch, and others see it once someone merges that branch.',
}

export function SourceKindPicker({
  kinds,
  onUpload,
}: {
  kinds: KindsRead
  /** A file is chosen on a page of its own, one for each way to load it. */
  onUpload: (kind: SourceKind) => void
}) {
  const [chosen, setChosen] = React.useState<string>()
  const extensions = React.useContext(InstalledExtensions)
  // One whose page an administrator switched off leads nowhere.
  const items =
    kinds.state === 'available'
      ? kinds.data.items.filter(
          ({ page }) => page === null || addedPage(extensions, page),
        )
      : []
  const picking = usePicked(items, ({ id }) => id, chosen, setChosen)
  if (kinds.state === 'unavailable')
    return (
      <ListPad>
        <Said tone="bad">
          The kinds of source could not be read. {kinds.error}
        </Said>
      </ListPad>
    )
  const kind = picking.row
  if (!kind)
    return (
      <ListPad className="flex flex-col gap-2">
        <Said>
          No installed package adds sources from here. <MoreKinds />
        </Said>
        <CommandLine command="phlo packages search ingestion" />
      </ListPad>
    )
  const { flow } = kind
  return (
    <Split
      name="source-kinds"
      picked={chosen !== undefined}
      list={
        <>
          <PickLines label="Kinds of source">
            {items.map((item) => {
              const Icon = item.flow === 'fields' ? DatabaseIcon : FileIcon
              return (
                <PickLine
                  key={item.id}
                  mark={
                    <Icon
                      aria-hidden
                      className="size-3.5 text-muted-foreground"
                    />
                  }
                  title={item.label}
                  picked={item.id === picking.id}
                  onPick={() => setChosen(item.id)}
                >
                  {item.description}
                </PickLine>
              )
            })}
          </PickLines>
          <ListPad className="text-[13px] text-text-2">
            <MoreKinds />
          </ListPad>
        </>
      }
      detail={
        <>
          <PickHeader
            title={kind.label}
            previous={picking.previous}
            next={picking.next}
            onBack={() => setChosen(undefined)}
            actions={
              flow === 'fields' ? null : (
                <Button onClick={() => onUpload(kind)}>Choose a file</Button>
              )
            }
          >
            {kind.description} It comes with{' '}
            <span className="font-mono text-[12px]">{kind.package}</span>.
          </PickHeader>
          {flow === 'fields' ? (
            <SourceKindForm key={kind.id} kind={kind} />
          ) : (
            <Block title="What happens next">
              <Said>{kind.next ?? whatNext[flow]}</Said>
            </Block>
          )}
        </>
      }
    />
  )
}
