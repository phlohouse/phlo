/** Lists the source kinds the installed ingestion packages declare; nothing is hard-coded. */
import * as React from 'react'
import { DatabaseIcon, FileIcon } from 'lucide-react'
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
      <p role="alert" className="text-sm text-bad-text">
        Source options could not be read: {kinds.error}
      </p>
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
        <h2 id="source-kinds-title" className="mb-1 text-[15px] font-medium">
          Add a source
        </h2>
        <p className="mb-4 text-[13px] text-muted-foreground">
          Each option comes from an ingestion package installed in this
          deployment.
        </p>
        {kinds.data.items.length ? (
          <div className="grid gap-2.5 sm:grid-cols-2 xl:grid-cols-3">
            {kinds.data.items.map((kind) => (
              <button
                key={kind.id}
                type="button"
                onClick={() =>
                  kind.flow === 'fields'
                    ? setSelected(kind)
                    : onUpload(kind.flow)
                }
                aria-pressed={selected?.id === kind.id}
                className="flex min-h-28 flex-col gap-2 rounded-xl border border-line p-3.5 text-left hover:border-border-strong"
              >
                <span className="flex items-center gap-2 text-sm">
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
              </button>
            ))}
          </div>
        ) : (
          <div className="rounded-xl border border-line p-6 text-sm text-muted-foreground">
            No installed package adds sources from Observatory. Run{' '}
            <code>phlo plugin search ingestion</code> to find one, add it to the
            project and restart services.
          </div>
        )}
      </section>
    </>
  )
}
