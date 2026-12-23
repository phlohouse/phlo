/** Lists the source kinds the installed ingestion packages declare; nothing is hard-coded. */
import * as React from 'react'
import { DatabaseIcon, FileIcon } from 'lucide-react'
import { Said } from '@/components/ui/notice'
import { Heading } from '@/components/ui/heading'
import { Button } from '@/components/ui/button'
import { SourceKindForm } from './source-kind-form'
import type { SourceKind } from '@/lib/data/api/sources'

type KindsRead =
  | { state: 'available'; data: { items: Array<SourceKind> } }
  | { state: 'unavailable'; error: string }

export function SourceKindPicker({
  kinds,
  onUpload,
}: {
  kinds: KindsRead
  /** A file is chosen on a page of its own, one for each way to load it. */
  onUpload: (flow: Exclude<SourceKind['flow'], 'fields'>) => void
}) {
  const [selected, setSelected] = React.useState<SourceKind | null>(null)
  if (kinds.state === 'unavailable')
    return (
      <Said tone="bad">Source options could not be read: {kinds.error}</Said>
    )
  return (
    <>
      {selected ? (
        <SourceKindForm
          key={selected.id}
          kind={selected}
          onClose={() => setSelected(null)}
        />
      ) : null}
      <section aria-labelledby="source-kinds-title">
        <Heading level={2} id="source-kinds-title" className="mb-1">
          Add a source
        </Heading>
        <p className="mb-4 text-[13px] text-muted-foreground">
          Each option comes from an ingestion package installed in this
          deployment.
        </p>
        {kinds.data.items.length ? (
          <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
            {kinds.data.items.map((kind) => (
              <Button
                variant="item"
                key={kind.id}
                onClick={() =>
                  kind.flow === 'fields'
                    ? setSelected(kind)
                    : onUpload(kind.flow)
                }
                aria-pressed={selected?.id === kind.id}
                className="min-h-28 flex-col items-start rounded-xl border border-line p-3.5"
              >
                <span className="flex items-center gap-2 text-[13px]">
                  {kind.flow !== 'fields' ? (
                    <FileIcon className="size-4 text-muted-foreground" />
                  ) : (
                    <DatabaseIcon className="size-4 text-muted-foreground" />
                  )}
                  {kind.label}
                </span>
                <span className="text-xs leading-relaxed text-muted-foreground">
                  {kind.description}
                </span>
                <span className="mt-auto font-mono text-[11px] text-muted-foreground">
                  {kind.package}
                </span>
              </Button>
            ))}
          </div>
        ) : (
          <div className="rounded-xl border border-line p-6 text-[13px] text-muted-foreground">
            No installed package adds sources from Observatory. Run{' '}
            <code>phlo plugin search ingestion</code> to find one, add it to the
            project and restart services.
          </div>
        )}
      </section>
    </>
  )
}
