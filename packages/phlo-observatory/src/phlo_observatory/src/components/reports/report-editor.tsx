/** Writes a report, with what it looks like beside it. Draws with the access of whoever writes. */
import * as React from 'react'
import { useBlocker } from '@tanstack/react-router'
import { Markdown } from '@/components/notebooks/markdown'
import { SqlEditor } from '@/components/query/sql-editor'
import { PageHeader } from '@/components/phlo/page'
import { ActionButton } from '@/components/phlo/action-button'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import { Split } from '@/components/ui/split'
import { drawReport, getReportGuide } from '@/lib/data/api/reports'
import {
  asValue,
  isReportName,
  reportName,
  titleIn,
  typed,
} from '@/lib/reports'
import { useRead } from '@/lib/use-read'
import { errorWords } from '@/lib/words'
import { ReportFrame } from './report-page'
import { reportLanguage } from './report-language'
import type { ReportValues } from '@/lib/data/api/reports'
import type { Env } from '@/lib/data/types'

type Drawn = { html: string; warnings: Array<string>; parameters: ReportValues }

/** The page as it was drawn last, what of, and what is wrong with the text since. */
function usePreview(env: Env, text: string) {
  const [drawn, setDrawn] = React.useState<Drawn | null>(null)
  const [of, setOf] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  // What someone typed for a parameter. The others keep the value that the report has.
  const [chosen, setChosen] = React.useState<Record<string, string>>({})
  const latest = React.useRef(0)
  const draw = async () => {
    const turn = ++latest.current
    setBusy(true)
    const values = Object.fromEntries(
      Object.entries(drawn?.parameters ?? {})
        .filter(([name]) => name in chosen)
        .map(([name, start]) => [name, asValue(chosen[name], start)]),
    )
    try {
      const answer = await drawReport({ data: { env, text, values } })
      if (turn !== latest.current) return
      if (answer.state === 'ok') {
        setDrawn(answer.data)
        setError(null)
        setOf(JSON.stringify([text, chosen]))
      } else setError(answer.message)
    } catch (reason) {
      if (turn === latest.current) setError(errorWords(reason))
    } finally {
      if (turn === latest.current) setBusy(false)
    }
  }
  return {
    drawn,
    error,
    busy,
    chosen,
    choose: (name: string, value: string) =>
      setChosen((before) => ({ ...before, [name]: value })),
    draw,
    changed: of !== null && of !== JSON.stringify([text, chosen]),
  }
}

type Preview = ReturnType<typeof usePreview>

function Parameters({ preview }: { preview: Preview }) {
  const parameters = Object.entries(preview.drawn?.parameters ?? {})
  if (!parameters.length) return null
  return (
    <form
      aria-label="Try other values"
      className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-1.5 border-b border-line px-3 py-1.5"
      onSubmit={(event) => {
        event.preventDefault()
        void preview.draw()
      }}
    >
      {parameters.map(([name, start]) => (
        <label
          key={name}
          className="flex items-center gap-2 text-[12.5px] text-muted-foreground"
        >
          <span className="font-mono">{name}</span>
          <Input
            aria-label={name}
            value={name in preview.chosen ? preview.chosen[name] : typed(start)}
            onChange={(event) => preview.choose(name, event.target.value)}
            className="w-36"
          />
        </label>
      ))}
      {/* Enter in a field sends the form. */}
      <Button type="submit" variant="link" size="none" className="sr-only">
        Preview with these values
      </Button>
    </form>
  )
}

function stateOf({ busy, changed, drawn }: Preview) {
  if (busy) return 'Drawing it…'
  if (changed) return 'You changed something since this was drawn'
  if (drawn) return 'With the data that you may see, right now'
  return 'Not drawn yet'
}

function PreviewPane({
  preview,
  title,
  onBack,
}: {
  preview: Preview
  title: string
  onBack: () => void
}) {
  const { drawn, busy } = preview
  return (
    <section
      aria-label="Preview"
      className="flex min-h-0 flex-1 flex-col"
      aria-busy={busy}
    >
      <div className="flex min-h-8 shrink-0 items-center gap-2 border-b border-line bg-sunken px-3 text-[12.5px] text-muted-foreground">
        <Button
          variant="link"
          onClick={onBack}
          className="@two/page:hidden"
          size="none"
        >
          Back to the text
        </Button>
        <Said as="span" className="mr-auto text-[12.5px]">
          {stateOf(preview)}
        </Said>
        <Button
          variant="outline"
          size="sm"
          disabled={busy}
          title="Ctrl or ⌘ and Enter"
          onClick={() => void preview.draw()}
        >
          Preview
        </Button>
      </div>
      <Parameters preview={preview} />
      {drawn?.warnings.length ? (
        <Notice tone="warn" strip className="border-t-0">
          <ul className="m-0 pl-4">
            {drawn.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </Notice>
      ) : null}
      {drawn ? (
        <ReportFrame title={`Preview of ${title}`} html={drawn.html} />
      ) : null}
    </section>
  )
}

function Guide({ env, onClose }: { env: Env; onClose: () => void }) {
  const guide = useRead(['report-guide', env], () =>
    getReportGuide({ data: { env } }),
  )
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-w-[860px]">
        <DialogHeader>
          <DialogTitle>How to write a report</DialogTitle>
        </DialogHeader>
        <DialogBody>
          {guide.value ? <Markdown source={guide.value} /> : null}
          <Said tone="bad">{guide.error}</Said>
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}

/** Runs once, for the report that the page opens with. */
function useFirst(work: () => Promise<void>) {
  const latest = React.useRef(work)
  React.useEffect(() => {
    void latest.current()
  }, [])
}

/** What is wrong with the name that someone gives a new report, or null. */
function wrongName(file: string, taken: Array<string>) {
  if (!isReportName(file))
    return 'Begin the name with a letter, and use small letters, digits and _.'
  if (taken.includes(file)) return 'There is a report with that name already.'
  return null
}

/** Saves with ⌘S too, and asks before someone leaves what is not saved. */
function useSaving(changed: boolean, work: () => Promise<string | null>) {
  const [saving, setSaving] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const saved = React.useRef(false)
  useBlocker({
    shouldBlockFn: () =>
      !saved.current &&
      changed &&
      !window.confirm('Leave this report without saving your changes?'),
    enableBeforeUnload: () => !saved.current && changed,
  })
  const save = async () => {
    if (saving) return
    setSaving(true)
    setError(null)
    saved.current = true
    const failure = await work().catch(errorWords)
    saved.current = failure === null
    setError(failure)
    setSaving(false)
  }
  const latest = React.useRef(save)
  latest.current = save
  React.useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || event.key !== 's') return
      event.preventDefault()
      void latest.current()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])
  return { saving, error, save }
}

/** The name of the report's file. Only a new report can be given another. */
function FileName({
  file,
  wrong,
  onChange,
}: {
  file: string
  wrong: boolean
  onChange?: (name: string) => void
}) {
  return (
    <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-1 border-b border-line bg-sunken px-3 text-[12.5px] text-muted-foreground">
      <span>reports/</span>
      {onChange ? (
        <Input
          aria-label="The name of its file"
          aria-invalid={wrong}
          value={file}
          onChange={(event) => onChange(event.target.value)}
          className="my-0.5 w-56 font-mono text-[12.5px] lg:h-6"
        />
      ) : (
        <span className="font-mono">{file}</span>
      )}
      <span>.md</span>
    </div>
  )
}

const SaveButton = ({
  saving,
  disabled,
  onSave,
}: {
  saving: boolean
  disabled: boolean
  onSave: () => void
}) => (
  <ActionButton
    operation="v1_report_save"
    disabled={saving || disabled}
    onClick={onSave}
  >
    {saving ? 'Saving…' : 'Save'}
  </ActionButton>
)

export function ReportEditor({
  env,
  name,
  start: opened,
  taken = [],
  asItIs = false,
  onSave,
  onClose,
}: {
  env: Env
  /** Null for a report that has no file yet. */
  name: string | null
  /** The text that it opens with. */
  start: string
  /** The names of the reports that are there. */
  taken?: Array<string>
  /** Whether saving does something also when nothing was typed. */
  asItIs?: boolean
  /** Resolves to what is wrong, or null once it is saved and the page has gone elsewhere. */
  onSave: (name: string, text: string) => Promise<string | null>
  onClose: () => void
}) {
  const [start] = React.useState(opened)
  const [text, setText] = React.useState(start)
  const [chosenName, setChosenName] = React.useState<string | null>(null)
  const [showing, setShowing] = React.useState(false)
  const [guide, setGuide] = React.useState(false)
  const preview = usePreview(env, text)
  useFirst(preview.draw)
  const isNew = name === null
  const heading = titleIn(text)
  const title = heading || name || 'New report'
  const file = name ?? chosenName ?? reportName(heading, taken)
  const problem = wrongName(file, taken)
  const { saving, error, save } = useSaving(text !== start, () =>
    problem ? Promise.resolve(problem) : onSave(file, text),
  )
  const nothing = text === start && !isNew && !asItIs
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Reports', to: '/reports' }]}
        title={isNew ? 'New report' : title}
        actions={
          <>
            <Button variant="ghost" onClick={() => setGuide(true)}>
              How to write one
            </Button>
            <Button
              variant="outline"
              className="@two/page:hidden"
              onClick={() => {
                setShowing(true)
                void preview.draw()
              }}
            >
              Preview
            </Button>
            <Button variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <SaveButton
              saving={saving}
              disabled={nothing || problem !== null}
              onSave={() => void save()}
            />
          </>
        }
      />
      <Split
        name="report"
        side="list"
        picked={showing}
        list={
          <section
            aria-label="Text"
            className="flex min-h-full flex-col @two/page:h-full @two/page:min-h-0"
          >
            <FileName
              file={file}
              wrong={problem !== null}
              onChange={isNew ? setChosenName : undefined}
            />
            <Notice tone="bad" strip className="whitespace-pre-wrap">
              {error ?? problem ?? preview.error}
            </Notice>
            <SqlEditor
              label="Text of the report"
              value={text}
              onChange={setText}
              onRun={() => void preview.draw()}
              language={reportLanguage}
              className="min-h-[50dvh] flex-1 @two/page:min-h-0"
            />
          </section>
        }
        detail={
          <PreviewPane
            preview={preview}
            title={title}
            onBack={() => setShowing(false)}
          />
        }
      />
      {guide ? <Guide env={env} onClose={() => setGuide(false)} /> : null}
    </>
  )
}
