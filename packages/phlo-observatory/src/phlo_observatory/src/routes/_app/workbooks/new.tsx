/** A workbook becomes tables: one that phlo knows the layout of, or a new one to mark. */
import * as React from 'react'
import { createFileRoute } from '@tanstack/react-router'
import { FileSpreadsheetIcon } from 'lucide-react'
import {
  addWorkbook,
  createWorkbookLayout,
  getWorkbookLayouts,
  lookAtWorkbook,
} from '@/lib/data/api/workbooks'
import { layoutName, layoutNameProblem } from '@/lib/workbooks'
import { cn } from '@/lib/utils'
import { errorWords } from '@/lib/words'
import { PageTitle } from '@/components/activity/panel'
import { InOrder, Quiet } from '@/components/file-tables/path'
import { PickFile, fileProblem } from '@/components/file-tables/pick-file'
import { ActionButton } from '@/components/phlo/action-button'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { Button } from '@/components/ui/button'
import { Labelled } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import { Pane } from '@/components/ui/split'
import { LayoutDraft } from '@/components/workbooks/layout-draft'
import {
  useWorkbooks,
  workbookForm,
} from '@/components/workbooks/use-workbooks'
import { WorkbookLooked } from '@/components/workbooks/workbook-look'
import type { WorkbookLook } from '@/lib/data/api/workbooks'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/workbooks/new')({
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps }) => getWorkbookLayouts({ data: deps }),
  // What someone is marking is not read again under their hands.
  staleTime: Infinity,
  gcTime: 0,
  head: () => ({ meta: [{ title: 'Tables from Excel workbooks · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: NewWorkbooks,
})

type Chosen = { file: File; look: WorkbookLook }

function NewWorkbooks() {
  const { env, items } = Route.useLoaderData()
  const [chosen, setChosen] = React.useState<Chosen | null>(null)
  const [fresh, setFresh] = React.useState(false)
  const [reading, setReading] = React.useState(false)
  const [error, setError] = React.useState<string | null>(null)
  const pick = async (file: File) => {
    setReading(true)
    setError(null)
    try {
      const answer = await lookAtWorkbook({ data: workbookForm(env, file) })
      if (answer.state === 'refused') setError(answer.message)
      else {
        setFresh(answer.data.layout === null)
        setChosen({ file, look: answer.data })
      }
    } catch (reason) {
      setError(errorWords(reason))
    } finally {
      setReading(false)
    }
  }
  const again = () => setChosen(null)
  if (!chosen)
    return (
      <>
        <PageHeader
          crumbs={[
            {
              label: 'Excel',
              to: '/sources',
              search: { tab: 'workbooks' },
            },
          ]}
          title="Choose a workbook"
        />
        <PageBody>
          <Choose
            reading={reading}
            error={error}
            onProblem={setError}
            onPick={(file) => void pick(file)}
          />
        </PageBody>
      </>
    )
  if (fresh)
    return (
      <Mark
        env={env}
        file={chosen.file}
        taken={items.map(({ name }) => name)}
        onAgain={again}
      />
    )
  return (
    <Known
      env={env}
      {...chosen}
      onAgain={again}
      onFresh={() => setFresh(true)}
    />
  )
}

function Choose({
  reading,
  error,
  onPick,
  onProblem,
}: {
  reading: boolean
  error: string | null
  onPick: (file: File) => void
  onProblem: (problem: string | null) => void
}) {
  const [over, setOver] = React.useState(false)
  const dropped = (event: React.DragEvent) => {
    event.preventDefault()
    setOver(false)
    const file = event.dataTransfer.files[0]
    if (!file || reading) return
    const problem = fileProblem(file, 'excel')
    onProblem(problem)
    if (!problem) onPick(file)
  }
  return (
    <>
      <PageTitle title="Load a form that people fill in with Excel">
        Show phlo where the values are in one workbook. It then reads every
        workbook with the same layout.
      </PageTitle>
      <div
        role="group"
        aria-label="Choose a workbook"
        onDragOver={(event) => {
          event.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={dropped}
        className={cn(
          'flex flex-col items-center gap-3 rounded-xl border border-dashed px-4 py-10 text-center',
          over ? 'border-primary bg-primary-soft' : 'border-border-strong',
        )}
      >
        <FileSpreadsheetIcon
          className="size-6 text-muted-foreground"
          aria-hidden
        />
        <PickFile
          kind="excel"
          disabled={reading}
          onProblem={onProblem}
          onPick={onPick}
        >
          {reading ? 'Reading it…' : 'Choose a workbook'}
        </PickFile>
        <Quiet>
          Or drop one here. An .xlsx or .xlsm file of up to 10 MB. Nothing is
          saved yet.
        </Quiet>
      </div>
      <Notice tone="bad">{error}</Notice>
      <div className="text-[13px]">
        <InOrder
          items={[
            {
              title: 'You mark the values once',
              more: 'Select a cell or a table on the sheet and name it.',
            },
            {
              title: 'phlo makes a table of the single values',
              more: 'It has one row for each workbook. Each table on the sheet becomes a table of its own.',
            },
            {
              title: 'You put more workbooks in the same folder',
              more: 'One that has something missing loads nothing until it is corrected, and phlo shows where.',
            },
          ]}
        />
      </div>
    </>
  )
}

/** A workbook that one of the project's layouts reads. */
function Known({
  env,
  file,
  look,
  onAgain,
  onFresh,
}: {
  env: Env
  file: File
  look: WorkbookLook
  onAgain: () => void
  onFresh: () => void
}) {
  const { doing, error, load } = useWorkbooks(env)
  const { problems } = look
  const name = look.layout ?? ''
  return (
    <>
      <PageHeader
        crumbs={[
          {
            label: 'Excel',
            to: '/sources',
            search: { tab: 'workbooks' },
          },
        ]}
        title={file.name}
        actions={
          <>
            <Button variant="outline" onClick={onAgain}>
              Choose another
            </Button>
            <Button
              variant={problems.length ? 'default' : 'outline'}
              onClick={onFresh}
            >
              Mark it as a new layout
            </Button>
            {problems.length ? null : (
              <ActionButton
                operation="v1_workbook_add"
                disabled={doing !== null}
                onClick={() =>
                  void load(name, () =>
                    addWorkbook({
                      data: workbookForm(env, file, { name, replace: 'false' }),
                    }),
                  )
                }
              >
                {doing ? 'Loading it…' : 'Add and load it'}
              </ActionButton>
            )}
          </>
        }
      />
      <Notice tone="bad" strip className="border-t-0">
        {error}
      </Notice>
      <Notice
        tone={problems.length ? 'warn' : 'ok'}
        strip
        className="border-t-0"
      >
        {problems.length
          ? `This looks like a workbook for ${name}, but it does not fit. Correct it in Excel and choose it again, or show phlo that its layout is another one.`
          : `phlo knows this layout. It goes with the other workbooks for ${name}.`}
      </Notice>
      <Pane>
        <WorkbookLooked look={look} />
      </Pane>
    </>
  )
}

const doingWords = {
  change: 'Making the tables…',
  load: 'Starting the load…',
}

/** A layout that phlo does not know yet. */
function Mark({
  env,
  file,
  taken,
  onAgain,
}: {
  env: Env
  file: File
  taken: Array<string>
  onAgain: () => void
}) {
  const [name, setName] = React.useState(() => layoutName(file.name))
  const saved = React.useRef(false)
  const { doing, error, setError, load } = useWorkbooks(env)
  const wrongName = layoutNameProblem(name, taken)
  return (
    <>
      <PageHeader
        crumbs={[
          {
            label: 'Excel',
            to: '/sources',
            search: { tab: 'workbooks' },
          },
        ]}
        title={`Mark the values in ${file.name}`}
        actions={
          <Button variant="outline" disabled={doing !== null} onClick={onAgain}>
            Choose another
          </Button>
        }
      />
      <LayoutDraft
        env={env}
        // Its tables begin with its name, so a wrong one is not tried.
        name={wrongName ? layoutName(file.name) : name}
        workbook={file}
        saved={saved}
        aside={({ text, fits }) => (
          <form
            className="flex flex-col gap-2"
            onSubmit={(event) => {
              event.preventDefault()
              if (text === null) return
              void load(
                name,
                () =>
                  createWorkbookLayout({
                    data: workbookForm(env, file, { name, text }),
                  }),
                () => {
                  saved.current = true
                },
              )
            }}
          >
            <Labelled label="Call it">
              <Input
                value={name}
                aria-invalid={wrongName !== null}
                aria-describedby="layout-name-help"
                disabled={doing !== null}
                autoComplete="off"
                spellCheck={false}
                onChange={(event) => {
                  setError(null)
                  setName(event.target.value)
                }}
              />
            </Labelled>
            <Quiet id="layout-name-help">
              {wrongName ??
                'What people call this form. Its tables begin with it.'}
            </Quiet>
            <ActionButton
              type="submit"
              operation="v1_workbook_layout_create"
              disabled={doing !== null || wrongName !== null || !fits}
            >
              {doing ? doingWords[doing] : 'Make the tables'}
            </ActionButton>
            {doing ? (
              <Said>This takes a few seconds the first time.</Said>
            ) : null}
            <Notice tone="bad">{error}</Notice>
          </form>
        )}
      />
    </>
  )
}
