/** One model of a change: what is wrong with it, its text, and the rows that come out different. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { PencilIcon } from 'lucide-react'
import {
  lineWords,
  modelWhy,
  ownTable,
  tableOf,
  tableWords,
} from '@/lib/changes'
import { diffLines } from '@/lib/line-diff'
import { isOpen } from '@/lib/models'
import { counted, sentence } from '@/lib/words'
import { Panel } from '@/components/activity/panel'
import { SqlText } from '@/components/ask/sql-text'
import { BeforeAfter } from '@/components/changes/before-after'
import { useStartWith } from '@/components/changes/change-list'
import { ActionButton } from '@/components/phlo/action-button'
import { TextDiff } from '@/components/phlo/text-diff'
import { SqlEditor } from '@/components/query/sql-editor'
import { Button, buttonVariants } from '@/components/ui/button'
import { Fold } from '@/components/ui/fold'
import { Notice, Said } from '@/components/ui/notice'
import { Block, ListPad, PickHeader } from '@/components/ui/split'
import type { Steps } from '@/components/activity/cause'
import type { Moves } from '@/components/changes/use-moves'
import type {
  Change,
  ChangeFile,
  ChangeTry,
  LeftOut,
  ModelInChange,
  TriedTable,
} from '@/lib/data/api/changes'
import type { Env } from '@/lib/data/types'

const isSql = ({ path }: Pick<ChangeFile, 'path'>) => path.endsWith('.sql')
const shownFiles = 20

/** The text of a change, with a long list of files cut short. */
export function Files({ files }: { files: Array<ChangeFile> }) {
  const [all, setAll] = React.useState(false)
  const [sql, others] = [files.filter(isSql), files.filter((it) => !isSql(it))]
  // What it says about itself comes with the SQL of a model that is new.
  const aside = sql.length && others.every(({ before }) => before === null)
  const shown = aside ? sql : [...sql, ...others]
  const cut = all ? shown : shown.slice(0, shownFiles)
  return (
    <>
      {cut.map((file) =>
        file.before === null && isSql(file) ? (
          <Block
            key={file.path}
            title="Its SQL"
            aside={<span className="font-mono">{file.path}</span>}
            flush
          >
            <SqlText className="border-t border-line-soft">
              {file.content.trimEnd()}
            </SqlText>
          </Block>
        ) : (
          <div key={file.path} className="shrink-0 border-b border-line p-3">
            <TextDiff {...file} />
          </div>
        ),
      )}
      {shown.length > cut.length ? (
        <ListPad>
          <Button variant="link" onClick={() => setAll(true)}>
            Show {counted(shown.length - cut.length, 'more file')}
          </Button>
        </ListPad>
      ) : null}
      {aside
        ? others.map((file) => (
            <div
              key={file.path}
              className="shrink-0 border-b border-line px-3 py-1"
            >
              <Fold
                title={
                  <>
                    Also adds <span className="font-mono">{file.path}</span>
                  </>
                }
              >
                <TextDiff {...file} />
              </Fold>
            </div>
          ))
        : null}
    </>
  )
}

function EditPane({
  item,
  files,
  moves,
  onClose,
  onBack,
}: {
  item: ModelInChange
  files: Array<ChangeFile>
  moves: Moves
  onClose: () => void
  onBack: () => void
}) {
  const [contents, setContents] = React.useState<Record<string, string>>(
    Object.fromEntries(files.map((file) => [file.path, file.content])),
  )
  return (
    <>
      <PickHeader
        title={tableOf(item.model)}
        code
        onBack={onBack}
        actions={
          <>
            <Button variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <ActionButton
              operation="v1_change_edit"
              disabled={moves.busy}
              onClick={() =>
                void moves.write(contents).then((went) => went && onClose())
              }
            >
              {moves.busy
                ? 'Saving…'
                : moves.mayTry && item.builds
                  ? 'Save and try it'
                  : 'Save'}
            </ActionButton>
          </>
        }
      >
        The live table carries on as it was.
      </PickHeader>
      <Notice strip tone="bad">
        {moves.error}
      </Notice>
      {files.map(({ path, before }) => (
        <div key={path} className="shrink-0 border-b border-line p-3">
          <Panel className="overflow-hidden">
            <div className="border-b border-line px-3 py-2 font-mono text-[12.5px] text-text-2">
              {path}
            </div>
            <div
              style={{
                height: `clamp(120px, ${contents[path].split('\n').length * 22 + 22}px, 60dvh)`,
              }}
            >
              <SqlEditor
                value={contents[path]}
                before={before ?? undefined}
                label={`Text of ${path}`}
                className="h-full"
                onChange={(text) =>
                  setContents((now) => ({ ...now, [path]: text }))
                }
              />
            </div>
          </Panel>
        </div>
      ))}
    </>
  )
}

/** Why it did not build, with the line that would put it right where phlo can tell. */
function Broken({
  asset,
  files,
  moves,
  open,
}: {
  asset: ChangeTry['assets'][number]
  files: Array<ChangeFile>
  moves: Moves
  open: boolean
}) {
  const { fix } = asset
  const now = files.find(({ path }) => path === fix?.path)
  const lines =
    fix && now
      ? diffLines(now.content, fix.content).filter(
          ({ kind }) => kind === 'added',
        ).length
      : 0
  return (
    <>
      <Notice strip tone="bad">
        <span>
          <span className="font-medium">It can’t be built yet.</span>{' '}
          {sentence(asset.reason ?? '')}
          {asset.reason && !/[.!?]$/.test(asset.reason) ? '.' : ''}
          {fix ? (
            <>
              {' '}
              The closest one is <span className="font-mono">{fix.use}</span>.
            </>
          ) : null}
        </span>
        {asset.error && asset.error !== asset.reason ? (
          <Fold title="The whole error">
            <pre className="m-0 font-mono text-[12.5px] [overflow-wrap:anywhere] whitespace-pre-wrap">
              {asset.error}
            </pre>
          </Fold>
        ) : null}
      </Notice>
      {fix && now && open ? (
        <Block
          title={`${lines === 1 ? 'One line fixes' : `${counted(lines, 'line')} fix`} it`}
          aside={
            <ActionButton
              operation="v1_change_edit"
              size="sm"
              disabled={moves.busy}
              onClick={() => void moves.write({ [fix.path]: fix.content })}
            >
              Use this fix
            </ActionButton>
          }
        >
          <TextDiff
            path={fix.path}
            before={now.content}
            content={fix.content}
          />
        </Block>
      ) : null}
    </>
  )
}

function ModelActs({
  env,
  change,
  item,
  moves,
  busy,
  onEdit,
  onUndo,
}: {
  env: Env
  change: Change
  item: ModelInChange
  moves: Moves
  busy: boolean
  onEdit: () => void
  onUndo: () => void
}) {
  if (isOpen(change))
    return (
      <>
        {change.models.length > 1 ? (
          <ActionButton
            operation="v1_change_leave_out"
            variant="outline"
            disabled={busy}
            onClick={() => void moves.leaveOut([item.model])}
          >
            Leave it out
          </ActionButton>
        ) : null}
        <ActionButton
          operation="v1_change_edit"
          variant="outline"
          disabled={busy}
          onClick={onEdit}
        >
          <PencilIcon /> Edit
        </ActionButton>
      </>
    )
  return change.state === 'live' && !item.undone ? (
    <>
      {item.builds ? (
        <Link
          to="/assets/$assetId"
          params={{ assetId: item.model }}
          search={{ env }}
          className={buttonVariants({ variant: 'outline' })}
        >
          Open the table
        </Link>
      ) : null}
      <ActionButton
        operation="v1_change_undo"
        variant="outline"
        disabled={busy}
        onClick={onUndo}
      >
        Undo it
      </ActionButton>
    </>
  ) : null
}

/** What the try found wrong with one model. */
function Found({
  asset,
  current,
  files,
  moves,
  open,
}: {
  asset: ChangeTry['assets'][number]
  current: boolean
  files: Array<ChangeFile>
  moves: Moves
  open: boolean
}) {
  const { failed_checks: checks } = asset
  return (
    <>
      {asset.error && current ? (
        <Broken asset={asset} files={files} moves={moves} open={open} />
      ) : null}
      {checks.length ? (
        <Notice strip tone="bad">
          <span className="font-medium">
            It was built, and does not pass{' '}
            {checks.length === 1 ? 'a check' : 'its checks'}.
          </span>{' '}
          {checks.join(', ')}
        </Notice>
      ) : null}
    </>
  )
}

export function ModelPane({
  env,
  change,
  item,
  run,
  moves,
  busy,
  editing,
  onEdit,
  onUndo,
  onBack,
  ...steps
}: Steps & {
  env: Env
  change: Change
  item: ModelInChange
  run: ChangeTry | null
  moves: Moves
  busy: boolean
  editing: boolean
  onEdit: (editing: boolean) => void
  onUndo: (model: string) => void
  onBack: () => void
}) {
  const { model } = item
  const files = change.contents.filter((file) => file.model === model)
  if (editing)
    return (
      <EditPane
        item={item}
        files={files}
        moves={moves}
        onClose={() => onEdit(false)}
        onBack={onBack}
      />
    )
  const asset = run?.assets.find(({ key }) => tableOf(key) === tableOf(model))
  const table = ownTable(model, run)
  const lines = item.new ? null : lineWords(item.added, item.removed)
  return (
    <>
      <PickHeader
        title={tableOf(model)}
        code
        onBack={onBack}
        {...steps}
        actions={
          <ModelActs
            env={env}
            change={change}
            item={item}
            moves={moves}
            busy={busy}
            onEdit={() => onEdit(true)}
            onUndo={() => onUndo(model)}
          />
        }
      >
        {modelWhy(change, model) || lines || 'A new table'}
      </PickHeader>
      {asset && run ? (
        <Found
          asset={asset}
          current={run.current}
          files={files}
          moves={moves}
          open={isOpen(change)}
        />
      ) : null}
      <Files files={files} />
      {run && table ? (
        <BeforeAfter
          env={env}
          change={change.id}
          name={run.name}
          table={table}
        />
      ) : null}
      {table?.same ? (
        <Said className="px-3 py-2">Its table comes out exactly the same.</Said>
      ) : null}
    </>
  )
}

/** A table that is built from the models, and comes out with other rows. */
export function FurtherPane({
  env,
  change,
  run,
  table,
  onBack,
  ...steps
}: Steps & {
  env: Env
  change: Change
  run: ChangeTry
  table: TriedTable
  onBack: () => void
}) {
  return (
    <>
      <PickHeader title={tableOf(table.table)} code onBack={onBack} {...steps}>
        Built again with this change. {tableWords(table)}.
      </PickHeader>
      <BeforeAfter env={env} change={change.id} name={run.name} table={table} />
    </>
  )
}

export function LeftOutPane({
  env,
  change,
  item,
  moves,
  busy,
  onBack,
  ...steps
}: Steps & {
  env: Env
  change: Change
  item: LeftOut
  moves: Moves
  busy: boolean
  onBack: () => void
}) {
  const starting = useStartWith(env, change)
  const open = isOpen(change)
  return (
    <>
      <PickHeader
        title={tableOf(item.model)}
        code
        onBack={onBack}
        {...steps}
        actions={
          <>
            <ActionButton
              operation="v1_change_left_out_delete"
              variant="outline"
              disabled={busy}
              onClick={() =>
                void moves
                  .deleteLeftOut(item.model)
                  .then((went) => went && onBack())
              }
            >
              Delete it
            </ActionButton>
            <ActionButton
              operation="v1_change_take_back"
              disabled={busy || starting.busy}
              onClick={() =>
                void (open
                  ? moves.takeBack(item.model)
                  : starting.start(item.model))
              }
            >
              {open ? 'Put it in' : 'Start a change with it'}
            </ActionButton>
          </>
        }
      >
        {item.note || 'Left out of this change'}
      </PickHeader>
      <Notice strip tone="bad">
        {starting.error}
      </Notice>
      <Block title="Its SQL" flush>
        <SqlText className="border-t border-line-soft">
          {item.sql.trimEnd()}
        </SqlText>
      </Block>
    </>
  )
}
