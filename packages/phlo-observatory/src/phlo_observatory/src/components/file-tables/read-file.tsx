/** What phlo read in a file, what it needs to ask, and the button that makes the table. */
import * as React from 'react'
import { createFileTable } from '@/lib/data/api/file-tables'
import {
  dayAndMonth,
  nameProblem,
  readDate,
  suggestedName,
  things,
  typeNames,
} from '@/lib/file-tables'
import { cn } from '@/lib/utils'
import { counted, number } from '@/lib/words'
import { PageTitle, Panel } from '@/components/activity/panel'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Beside, InOrder, NextCard, Problem, Quiet, WithNext } from './path'
import { PickFile } from './pick-file'
import { useNewFile } from './start'
import { useLoad } from './use-load'
import type { CsvUpload } from '@/lib/data/api/uploads'
import type { ColumnType, DateOrder } from '@/lib/data/api/file-tables'
import type { Env } from '@/lib/data/types'

/** What a column becomes. A date also says which number comes first. */
type Choice =
  Exclude<ColumnType, 'date'> | DateOrder | 'left_out' | 'unanswered'
type Question = CsvUpload['questions'][number]

const isOrder = (choice: Choice): choice is DateOrder =>
  ['iso', 'day_first', 'month_first'].includes(choice)

const choiceNames: Record<Choice, string> = {
  string: typeNames.string,
  integer: typeNames.integer,
  number: typeNames.number,
  boolean: typeNames.boolean,
  iso: typeNames.date,
  day_first: 'Date, day first',
  month_first: 'Date, month first',
  left_out: 'Left out',
  unanswered: 'Date',
}

function firstChoices(upload: CsvUpload) {
  const questions = new Map(upload.questions.map((item) => [item.column, item]))
  return Object.fromEntries(
    upload.columns.map(({ column, type, date_format: order }) => {
      const question = questions.get(column)
      const choice: Choice =
        question?.kind === 'empty_column'
          ? 'left_out'
          : question
            ? (question.likely ?? 'unanswered')
            : type === 'date'
              ? order
              : type
      return [column, choice]
    }),
  )
}

const ordinal = (date: string) => {
  const last = Number(date.at(-1))
  const teen = date.length > 1 && date.startsWith('1')
  return `${date}${teen ? 'th' : (['th', 'st', 'nd', 'rd'][last] ?? 'th')}`
}
const theDay = (iso: string) => {
  const [date = '', month = ''] = dayAndMonth(iso).split(' ')
  return `the ${ordinal(date)} of ${month}`
}

function asked(question: Question, rows: number, many: string) {
  if (question.kind === 'empty_column')
    return {
      title: `The ${question.column} column is empty. Keep it?`,
      says: `None of the ${number(rows)} ${many} has one.`,
      answers: [
        { value: 'left_out' as const, label: 'Leave it out' },
        { value: 'string' as const, label: 'Keep it' },
      ],
    }
  const { example, day_first: day, month_first: month, column } = question
  return {
    title: `Is ${example} ${day ? theDay(day) : 'written day first'}?`,
    says: `Every date in ${column} could be read either way.`,
    answers: [
      { value: 'day_first' as const, label: 'Yes, day first' },
      {
        value: 'month_first' as const,
        label: month ? `No, ${dayAndMonth(month)}` : 'No, month first',
      },
    ],
  }
}

function Ask({
  place,
  question,
  choice,
  rows,
  many,
  onAnswer,
}: {
  place: number
  question: Question
  choice: Choice
  rows: number
  many: string
  onAnswer: (choice: Choice) => void
}) {
  const { title, says, answers } = asked(question, rows, many)
  return (
    <Panel
      role="group"
      aria-label={title}
      className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4"
    >
      <span
        aria-hidden
        className="inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-warn-soft text-xs font-medium text-warn-ink"
      >
        {place}
      </span>
      <div className="min-w-[220px] flex-1">
        <h3 className="m-0 text-[13px] font-medium [overflow-wrap:anywhere]">
          {title}
        </h3>
        <Quiet>{says}</Quiet>
      </div>
      <div className="flex gap-2">
        {answers.map(({ value, label }) => (
          <button
            key={value}
            type="button"
            aria-pressed={choice === value}
            onClick={() => onAnswer(value)}
            className={cn(
              'h-9 cursor-pointer rounded-full border px-3.5 text-[13px] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring lg:h-8',
              choice === value
                ? 'border-foreground bg-foreground text-background'
                : 'border-border bg-card text-text-2 hover:bg-soft',
            )}
          >
            {label}
          </button>
        ))}
      </div>
    </Panel>
  )
}

const shownRows = 8

function Preview({
  upload,
  choices,
  onChoice,
}: {
  upload: CsvUpload
  choices: Record<string, Choice>
  onChoice: (column: string, choice: Choice) => void
}) {
  const rows = upload.raw_rows.slice(0, shownRows)
  return (
    <section aria-label="How it will look" className="min-w-0">
      <div className="flex items-baseline gap-2.5 pb-2">
        <h3 className="m-0 text-sm font-medium">How it will look</h3>
        <Quiet>
          {rows.length < (upload.row_count ?? 0)
            ? `First ${rows.length} of ${counted(upload.row_count ?? 0, 'row')}`
            : counted(rows.length, 'row')}
        </Quiet>
      </div>
      <div
        tabIndex={0}
        role="region"
        aria-label="The first rows. Scroll sideways for all columns."
        className="overflow-x-auto focus-visible:outline-2 focus-visible:outline-ring"
      >
        <table className="w-full min-w-max border-collapse text-[13px]">
          <thead>
            <tr>
              {upload.columns.map(({ column, name }) => {
                const choice = choices[column] ?? 'string'
                return (
                  <th
                    key={column}
                    className="border-b border-line pr-5 pb-2 text-left align-top font-normal"
                  >
                    <span className="block font-mono text-xs">{name}</span>
                    <select
                      aria-label={`What ${name} is`}
                      value={choice}
                      onChange={(event) =>
                        onChoice(column, event.target.value as Choice)
                      }
                      className="-ml-1 h-7 cursor-pointer rounded-md bg-transparent px-0.5 text-[12.5px] text-muted-foreground hover:bg-soft hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
                    >
                      {(Object.keys(choiceNames) as Array<Choice>)
                        .filter(
                          (item) =>
                            item === choice ||
                            !['iso', 'unanswered'].includes(item),
                        )
                        .map((item) => (
                          <option key={item} value={item}>
                            {choiceNames[item]}
                          </option>
                        ))}
                    </select>
                  </th>
                )
              })}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr key={index}>
                {upload.columns.map(({ column }) => (
                  <td
                    key={column}
                    className="h-[34px] max-w-[260px] truncate border-b border-line-soft pr-5 whitespace-nowrap"
                  >
                    <Value
                      text={row[column] ?? ''}
                      choice={choices[column] ?? 'string'}
                    />
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function Value({ text, choice }: { text: string; choice: Choice }) {
  if (choice === 'left_out')
    return <s className="text-faint">{text || 'Empty'}</s>
  if (!text) return <span className="text-faint">Empty</span>
  if (isOrder(choice))
    return (
      <span className="rounded-md bg-info-soft px-1.5 py-0.5 text-info">
        {readDate(text, choice)}
      </span>
    )
  return ['integer', 'number'].includes(choice) ? (
    <span className="font-mono text-[12.5px]">{text}</span>
  ) : (
    text
  )
}

function titleFor(upload: CsvUpload, many: string) {
  const read = `phlo read ${number(upload.row_count ?? 0)} ${many}`
  const questions = upload.questions.length
  return questions
    ? `${read} and has ${counted(questions, 'question')}`
    : `${read}. It has no questions`
}

const doingWords = {
  change: 'Making the table…',
  load: 'Starting the load…',
}

const canLoad = (choices: Array<Choice>) =>
  !choices.includes('unanswered') &&
  choices.some((choice) => choice !== 'left_out')

function saidBelow(choices: Array<Choice>, busy: boolean) {
  if (busy) return 'This takes a few seconds the first time.'
  if (choices.includes('unanswered'))
    return 'Answer the question about the dates first.'
  return canLoad(choices)
    ? 'Nothing is saved until you press this.'
    : 'Keep at least one column.'
}

function LoadIt({
  name,
  onName,
  rows,
  choices,
  doing,
  error,
  onLoad,
}: {
  name: string
  onName: (name: string) => void
  rows: number
  choices: Array<Choice>
  doing: 'change' | 'load' | null
  error: string | null
  onLoad: () => void
}) {
  const { one, many } = things(name)
  const wrongName = nameProblem(name)
  return (
    <NextCard title="Load it">
      <form
        className="flex flex-col gap-3"
        onSubmit={(event) => {
          event.preventDefault()
          onLoad()
        }}
      >
        <label className="flex flex-col gap-1.5">
          <span className="font-medium">Call the table</span>
          <Input
            value={name}
            aria-invalid={wrongName !== null}
            aria-describedby="table-name-help"
            disabled={doing !== null}
            autoComplete="off"
            spellCheck={false}
            onChange={(event) => onName(event.target.value)}
          />
        </label>
        <Quiet id="table-name-help">
          {wrongName ?? 'Short and plain is best. People will search for it.'}
        </Quiet>
        <Button
          type="submit"
          disabled={doing !== null || wrongName !== null || !canLoad(choices)}
        >
          {doing ? doingWords[doing] : `Load ${counted(rows, one, many)}`}
        </Button>
        <Problem>{error}</Problem>
        <Quiet>{saidBelow(choices, doing !== null)}</Quiet>
      </form>
    </NextCard>
  )
}

export function ReadFile({ env, upload }: { env: Env; upload: CsvUpload }) {
  const [name, setName] = React.useState(() => suggestedName(upload.filename))
  const [choices, setChoices] = React.useState(() => firstChoices(upload))
  const { doing, error, setError, load } = useLoad(env, name)
  const another = useNewFile(env)
  const rows = upload.row_count ?? 0
  const { many } = things(name)
  const choose = (column: string, choice: Choice) => {
    setError(null)
    setChoices((all) => ({ ...all, [column]: choice }))
  }
  const make = () =>
    load(() =>
      createFileTable({
        data: {
          env,
          table: name,
          upload_id: upload.upload_id,
          columns: upload.columns.map(({ column, name: called }) => {
            const choice = choices[column] ?? 'string'
            const order = isOrder(choice) ? choice : null
            return {
              source: column,
              name: called,
              type: order
                ? ('date' as const)
                : choice === 'left_out' || choice === 'unanswered'
                  ? ('string' as const)
                  : (choice as ColumnType),
              dates: order,
              left_out: choice === 'left_out',
            }
          }),
        },
      }),
    )
  const chooseAnother = (
    <PickFile
      variant="outline"
      disabled={another.busy !== null || doing !== null}
      onProblem={another.setError}
      onPick={(file) => void another.file(file)}
    >
      {another.busy ? 'Reading it…' : 'Choose another'}
    </PickFile>
  )
  if (upload.parse_errors.length || !rows)
    return (
      <div className="flex flex-col items-start gap-4 px-4 py-6 lg:px-8">
        <PageTitle title={`phlo can’t read ${upload.filename}`}>
          Nothing was saved. Correct this in the file, then choose it again.
        </PageTitle>
        <Problem>{upload.parse_errors[0] ?? 'The file has no rows.'}</Problem>
        {chooseAnother}
        <Problem>{another.error}</Problem>
      </div>
    )
  return (
    <WithNext
      next={
        <>
          <LoadIt
            name={name}
            onName={(next) => {
              setError(null)
              setName(next)
            }}
            rows={rows}
            choices={Object.values(choices)}
            doing={doing}
            error={error}
            onLoad={() => void make()}
          />
          <Beside title="What happens next">
            <InOrder
              items={[
                {
                  title: 'phlo keeps your file as it is',
                  more: 'So you can always go back to it.',
                  mark: doing ? 'ok' : 'none',
                },
                {
                  title:
                    rows === 1
                      ? 'The row is checked first'
                      : `All ${number(rows)} rows are checked first`,
                  more: 'A bad row stops the load.',
                },
                {
                  title: 'You get a table',
                  more: 'Everyone in the project can see it.',
                },
              ]}
            />
          </Beside>
          <Beside title="Not the right file?">
            {chooseAnother}
            <Problem>{another.error}</Problem>
            <Quiet>
              CSV files up to 10 MB work here. A table can have many of them.
            </Quiet>
          </Beside>
        </>
      }
    >
      <PageTitle title={titleFor(upload, many)}>
        It worked out {upload.questions.length ? 'the other' : 'all the'}{' '}
        columns by itself. You can change what each one is below.
      </PageTitle>
      {upload.questions.length ? (
        <div className="flex flex-col gap-3.5">
          {upload.questions.map((question, index) => (
            <Ask
              key={`${question.kind}:${question.column}`}
              place={index + 1}
              question={question}
              choice={choices[question.column] ?? 'string'}
              rows={rows}
              many={many}
              onAnswer={(choice) => choose(question.column, choice)}
            />
          ))}
        </div>
      ) : null}
      <Preview upload={upload} choices={choices} onChoice={choose} />
    </WithNext>
  )
}
