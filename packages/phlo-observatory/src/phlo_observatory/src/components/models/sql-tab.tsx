/** A model's SQL, to read and to change. The live model stays as it is until the change goes live. */
import * as React from 'react'
import { useNavigate } from '@tanstack/react-router'
import { FlaskConicalIcon } from 'lucide-react'
import { getAssetPreview } from '@/lib/data/api/assets'
import { editChange, runChange, startChange } from '@/lib/data/api/changes'
import { lineWords } from '@/lib/changes'
import { diffLines } from '@/lib/line-diff'
import { isOpen } from '@/lib/models'
import { remember, useRemembered } from '@/lib/remembered'
import { errorWords } from '@/lib/words'
import { useActs } from '@/components/changes/use-change'
import { WhichChange, useInto } from '@/components/changes/which-change'
import { ActionButton } from '@/components/phlo/action-button'
import { SqlEditor } from '@/components/query/sql-editor'
import { RowsGrid } from '@/components/assets/rows'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { Notice, Said } from '@/components/ui/notice'
import type { AssetPreview } from '@/lib/data/api/assets'
import type { PickedModel } from '@/lib/data/api/models'
import type { ModelSource } from '@/lib/data/api/transform'
import type { Env } from '@/lib/data/types'

type Unsaved = { on: string; text: string } | null
const parse = (stored: unknown): Unsaved =>
  typeof stored === 'object' &&
  stored !== null &&
  'on' in stored &&
  'text' in stored &&
  typeof stored.on === 'string' &&
  typeof stored.text === 'string'
    ? { on: stored.on, text: stored.text }
    : null

/** The text someone is writing. It is kept in this browser until it is saved as a change. */
export function useModelText(
  env: Env,
  { model, change }: PickedModel,
  source: ModelSource,
) {
  const acts = useActs()
  const navigate = useNavigate()
  const into = useInto(env, change === null)
  const key = `phlo:model-text:${env}:${model}`
  const kept = useRemembered(key, parse)
  const file = change?.contents.find((item) => item.path === source.path)
  const saved = file?.content ?? source.sql
  const on = change?.digest ?? source.digest
  // Written against another text than the one that is there now: it still counts.
  const text = kept?.text ?? saved
  const write = (next: string) =>
    remember(key, next === saved ? null : { on, text: next })
  const save = async (andTry: boolean) => {
    let id = change?.id
    const went = await acts.act(
      async () => {
        if (text !== saved)
          id = (
            change
              ? await editChange({
                  data: {
                    env,
                    id: change.id,
                    digest: change.digest,
                    contents: { [source.path]: text },
                  },
                })
              : await startChange({
                  data: { env, model, sql: text, note: '', into: into.into },
                })
          ).id
        remember(key, null)
        into.pick(null)
      },
      async () => {
        if (andTry && id) await runChange({ data: { env, id, what: 'try' } })
      },
    )
    // Also when the try was refused: what was written is on that page.
    if (id && (went ? andTry : text !== saved && id !== change?.id))
      await navigate({
        to: '/changes/$changeId',
        params: { changeId: id },
        search: { env, model },
      })
  }
  return {
    ...acts,
    into,
    text,
    write,
    save,
    unsaved: text !== saved,
    different: text !== source.sql,
    empty: !text.trim(),
    outdated: kept !== null && kept.on !== on,
    reset: () => remember(key, null),
  }
}
export type ModelText = ReturnType<typeof useModelText>

export function ModelActions({
  writing: { unsaved, different, empty, busy, save, reset, into },
  hasChange,
}: {
  writing: ModelText
  hasChange: boolean
}) {
  return (
    <>
      {unsaved ? (
        <>
          {hasChange ? null : <WhichChange into={into} className="w-56" />}
          <Button variant="outline" disabled={busy} onClick={reset}>
            Undo what I typed
          </Button>
          <ActionButton
            operation={hasChange ? 'v1_change_edit' : 'v1_change_create'}
            variant="outline"
            disabled={busy || empty}
            title={empty ? 'Write some SQL first' : undefined}
            onClick={() => void save(false)}
          >
            Save it
          </ActionButton>
        </>
      ) : null}
      <ActionButton
        operation="v1_change_try"
        disabled={busy || !different || empty}
        title={
          empty
            ? 'Write some SQL first'
            : different
              ? undefined
              : 'Change something first'
        }
        onClick={() => void save(true)}
      >
        <FlaskConicalIcon /> {busy ? 'Asking…' : 'Try it'}
      </ActionButton>
    </>
  )
}

function useRows(env: Env, asset: string) {
  const [read, setRead] = React.useState<{
    asset: string
    rows: AssetPreview | null
    error: string | null
  } | null>(null)
  React.useEffect(() => {
    let wanted = true
    getAssetPreview({ data: { env, id: asset, limit: 10 } }).then(
      (rows) => wanted && setRead({ asset, rows, error: null }),
      (reason) =>
        wanted && setRead({ asset, rows: null, error: errorWords(reason) }),
    )
    return () => {
      wanted = false
    }
  }, [env, asset])
  return read?.asset === asset ? read : null
}

export function SqlTab({
  env,
  picked,
  source,
  writing,
}: {
  env: Env
  picked: PickedModel
  source: ModelSource
  writing: ModelText
}) {
  const others = picked.changes.filter(
    (change) => isOpen(change) && !change.mine,
  )
  const lines = diffLines(source.sql, writing.text)
  const count = (kind: 'added' | 'removed') =>
    lines.filter((line) => line.kind === kind).length
  const read = useRows(env, picked.model)
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col">
      {source.fixed_because ? (
        <Notice strip tone="info">
          {source.fixed_because}
        </Notice>
      ) : writing.different ? (
        <Notice strip tone="info">
          You have {lineWords(count('added'), count('removed'))}.{' '}
          {writing.unsaved
            ? 'Nobody else sees this yet.'
            : 'It is kept as a change.'}{' '}
          The live table carries on as it was.
        </Notice>
      ) : null}
      {writing.outdated ? (
        <Notice strip tone="warn">
          The model changed after you typed this. The marked lines show what
          your text makes different now.
        </Notice>
      ) : null}
      {others.length ? (
        <Notice strip tone="warn">
          {others[0].by} is changing this model too.
        </Notice>
      ) : null}
      <Said tone="bad" className="px-4 py-2 @two/page:px-5">
        {writing.error}
      </Said>
      <div
        className="min-h-[200px] shrink-0"
        style={{
          height: `clamp(200px, ${writing.text.split('\n').length * 22 + 22}px, 56dvh)`,
        }}
      >
        <SqlEditor
          key={picked.model}
          value={writing.text}
          before={source.sql}
          readOnly={source.fixed_because !== null}
          onChange={writing.write}
          onRun={
            writing.different && !writing.busy
              ? () => void writing.save(true)
              : undefined
          }
          label={`SQL of ${picked.model}`}
          className="h-full"
        />
      </div>
      <section className="flex min-w-0 flex-col gap-2.5 border-t border-line p-4 @two/page:px-5">
        <Heading level={3}>What the live table holds</Heading>
        {!read ? (
          <Said>Reading its first rows…</Said>
        ) : read.rows ? (
          <RowsGrid
            label="What the live table holds"
            columns={read.rows.columns}
            rows={read.rows.rows}
            hidden={null}
          />
        ) : (
          <Said>{read.error}</Said>
        )}
      </section>
    </div>
  )
}
