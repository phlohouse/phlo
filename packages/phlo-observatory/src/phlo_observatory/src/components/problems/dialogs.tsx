/** What someone can do about a problem in a dialog: pause, hand over, report and solve. */
import * as React from 'react'
import {
  changeProblem,
  getProblemPeople,
  reportProblem,
  solveProblem,
} from '@/lib/data/api/problems'
import { solutionSchema } from '@/lib/data/api/assistant'
import { askForMore } from '@/lib/data/api/issues'
import { moment, useTimeZone } from '@/lib/time'
import { useRead } from '@/lib/use-read'
import { are, counted, ownerName, tableName } from '@/lib/words'
import { SayDialog, SayForm } from '@/components/assets/say-form'
import { JobName } from '@/components/jobs/job-name'
import {
  WhereFields,
  useTrackers,
  useWhere,
} from '@/components/problems/issues'
import {
  AddsToReport,
  ReportedAlready,
  WrittenBy,
  useWritten,
} from '@/components/problems/written'
import { nameOf } from '@/components/problems/people'
import {
  problemKey,
  readProblemsAgain,
  useRequestKeys,
} from '@/components/problems/use-problem'
import { useActionPermission } from '@/components/phlo/action-availability'
import { SigningNote, useSigning } from '@/components/phlo/signing'
import { OptionCard, RadioGroup } from '@/components/ui/checkbox'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input, Textarea } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import { Select } from '@/components/ui/select'
import { Line, Lines } from '@/components/ui/split'
import type { Issue, Tracker } from '@/lib/data/api/issues'
import type {
  Evidence,
  Problem,
  ProblemDetail,
  WaitingSchedule,
} from '@/lib/data/api/problems'
import type { Env } from '@/lib/data/types'

type AskProps = {
  env: Env
  problem: ProblemDetail
  open: boolean
  onClose: () => void
}

/** Sends it, and has every page read the problems again. */
async function sent(work: Promise<unknown>) {
  await work
  await readProblemsAgain()
  return null
}

const whyPause = ({ kind, table_count: tables }: ProblemDetail) =>
  kind === 'load' || kind === 'late'
    ? `These schedules build from the ${tables === 1 ? 'table' : `${tables} tables`} that ${are(tables)} behind, so for now they would only build the same numbers again.`
    : 'These schedules build from the table, so for now they would build on numbers that are wrong.'

const startAgain = {
  load: 'once it has all loaded',
  check: 'once the check passes',
  late: 'once it has loaded',
  report: 'once somebody says that it’s solved',
} satisfies Record<ProblemDetail['kind'], string>

export function PauseDialog({
  schedules,
  now,
  open,
  onClose,
  ...about
}: AskProps & {
  /** Those that run now. */
  schedules: Array<WaitingSchedule>
  now: string
}) {
  const zone = useTimeZone()
  const { env, problem } = about
  return (
    <SayDialog open={open} onClose={onClose}>
      <SayForm
        title="Pause what’s built from it"
        about={problem.title}
        ready={schedules.length > 0}
        verb={`Pause ${counted(schedules.length, 'schedule')}`}
        doing="Pausing…"
        save={() =>
          sent(
            changeProblem({
              data: {
                env,
                id: problem.id,
                key: crypto.randomUUID(),
                change: {
                  do: 'pause',
                  schedule_ids: schedules.map((one) => one.schedule_id),
                },
              },
            }),
          )
        }
        onClose={onClose}
      >
        <p className="m-0 text-[13px] leading-normal">{whyPause(problem)}</p>
        <Lines label="Schedules">
          {schedules.map((one) => (
            <Line
              key={one.schedule_id}
              aside={
                one.next_at ? `Next at ${moment(one.next_at, zone, now)}` : null
              }
            >
              <JobName id={one.job_id} />
            </Line>
          ))}
        </Lines>
        <Said>
          They start again by themselves {startAgain[problem.kind]}. You can
          also start them by hand.
        </Said>
      </SayForm>
    </SayDialog>
  )
}

export function HandOverDialog({ open, onClose, ...about }: AskProps) {
  return (
    <SayDialog open={open} onClose={onClose}>
      <HandOverForm {...about} onClose={onClose} />
    </SayDialog>
  )
}

function HandOverForm({ env, problem, onClose }: Omit<AskProps, 'open'>) {
  const { keyFor } = useRequestKeys()
  const [to, setTo] = React.useState<string>()
  const people = useRead(problemKey(env, 'people'), () =>
    getProblemPeople({ data: { env } }),
  )
  return (
    <SayForm
      title="Hand it over"
      about={problem.title}
      ready={to !== undefined}
      verb="Hand over"
      doing="Handing over…"
      save={() => {
        const change = {
          do: 'take',
          to,
          instead_of: problem.taker?.id,
        } as const
        return sent(
          changeProblem({
            data: { env, id: problem.id, key: keyFor(change), change },
          }),
        )
      }}
      onClose={onClose}
    >
      <Ready read={people} lines={2}>
        {({ items }) => {
          const others = items.filter(
            ({ id, you }) => !you && id !== problem.taker?.id,
          )
          return others.length ? (
            <Field>
              <FieldLabel>Who takes it</FieldLabel>
              <Select
                aria-label="Who takes it"
                value={to}
                onValueChange={setTo}
                options={others.map((one) => ({
                  value: one.id,
                  label: nameOf(one),
                }))}
              />
              <FieldDescription>
                They hear about it. Everyone who has signed in here before is in
                this list.
              </FieldDescription>
            </Field>
          ) : (
            <Said>
              Nobody else has signed in here yet, so there is nobody to hand it
              to. You can let go of it instead.
            </Said>
          )
        }}
      </Ready>
    </SayForm>
  )
}

type NoteProps = { env: Env; problem: Problem; onClose: () => void }

export function NoteDialog({ open, ...about }: NoteProps & { open: boolean }) {
  return (
    <SayDialog open={open} onClose={about.onClose}>
      <NoteForm {...about} />
    </SayDialog>
  )
}

function NoteForm({ env, problem, onClose }: NoteProps) {
  const { keyFor } = useRequestKeys()
  const [text, setText] = React.useState('')
  return (
    <SayForm
      title="Add a note"
      about={problem.title}
      ready={Boolean(text.trim())}
      verb="Add the note"
      doing="Adding it…"
      save={() => {
        const change = { do: 'notes', text: text.trim() } as const
        return sent(
          changeProblem({
            data: { env, id: problem.id, key: keyFor(change), change },
          }),
        )
      }}
      onClose={onClose}
    >
      <Field>
        <FieldLabel>What you saw</FieldLabel>
        <Textarea
          rows={4}
          maxLength={10_000}
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <FieldDescription>
          Everyone who opens the problem can read it.
        </FieldDescription>
      </Field>
    </SayForm>
  )
}

export function ReportDialog({
  open,
  onClose,
  ...about
}: Omit<ReportProps, 'onClose'> & { open: boolean; onClose: () => void }) {
  return (
    <SayDialog open={open} onClose={onClose}>
      <ReportForm {...about} onClose={onClose} />
    </SayDialog>
  )
}

/** What somebody asked for, and where that is followed. */
export type Asked = { table: string; title: string; issue: Issue }

type ReportProps = {
  env: Env
  table: string
  owner: string | null
  /** They asked for something new, and it has an issue now. */
  onAsked?: (asked: Asked) => void
  onClose: () => void
}

/** The trackers in which this person can ask for something new. */
export function useAskingIn(env: Env, enabled = true) {
  const { allowed } = useActionPermission('v1_issue_create')
  return useTrackers(env, enabled && allowed).filter(({ needs }) => !needs)
}

function ReportForm(props: ReportProps) {
  const trackers = useAskingIn(props.env, Boolean(props.onAsked))
  const [what, setWhat] = React.useState('wrong')
  if (!trackers.length) return <WrongForm {...props} />
  const Form = what === 'new' ? WishForm : WrongForm
  return (
    <Form {...props} trackers={trackers}>
      <RadioGroup
        value={what}
        onValueChange={(next) => setWhat(String(next))}
        className="flex-col"
      >
        <OptionCard
          value="wrong"
          title="Something is wrong"
          hint="Everyone who opens the table sees it until it’s solved."
        />
        <OptionCard
          value="new"
          title="I need something new"
          hint={`A column, a table or a report. It becomes an issue in ${trackers.length > 1 ? 'your tracker' : trackers[0].title}.`}
        />
      </RadioGroup>
    </Form>
  )
}

type AskFormProps = ReportProps & {
  trackers?: Array<Tracker>
  /** The choice between the two forms. */
  children?: React.ReactNode
}

function WishForm({
  env,
  table,
  onAsked,
  onClose,
  trackers = [],
  children,
}: AskFormProps) {
  const { keyFor } = useRequestKeys()
  const [title, setTitle] = React.useState('')
  const [text, setText] = React.useState('')
  const where = useWhere(env, trackers)
  const { tracker, place } = where
  return (
    <SayForm
      title="Ask for something new"
      about={`About ${tableName(table)}`}
      ready={Boolean(title.trim() && tracker && place)}
      verb="Create issue"
      doing="Creating it…"
      save={async () => {
        if (!tracker || !place) return null
        const wish = {
          asset_id: table,
          tracker: tracker.name,
          place,
          title: title.trim(),
          text,
        }
        const issue = await askForMore({
          data: { env, key: keyFor(wish), ...wish },
        })
        onAsked?.({ table, title: wish.title, issue })
        return null
      }}
      onClose={onClose}
    >
      {children}
      <Field>
        <FieldLabel>What you need</FieldLabel>
        <Input
          maxLength={200}
          value={title}
          placeholder="Such as: refunds split by reason"
          onChange={(event) => setTitle(event.target.value)}
        />
      </Field>
      <Field>
        <FieldLabel optional>What it’s for</FieldLabel>
        <Textarea
          rows={4}
          maxLength={10_000}
          value={text}
          placeholder="What you want to find out, and by when"
          onChange={(event) => setText(event.target.value)}
        />
      </Field>
      <WhereFields where={where} />
      <Said>
        The issue has the name of the table. {tracker?.readers} You get a link
        to follow it.
      </Said>
    </SayForm>
  )
}

function WrongForm({ env, table, owner, onClose, children }: AskFormProps) {
  const { keyFor } = useRequestKeys()
  const [title, setTitle] = React.useState('')
  const [says, setSays] = React.useState('')
  const [facts, setFacts] = React.useState<Array<Evidence>>([])
  return (
    <SayForm
      title="Report a problem"
      about={`About ${tableName(table)}`}
      ready={Boolean(title.trim())}
      verb="Report it"
      doing="Reporting…"
      save={() => {
        const report = {
          asset_id: table,
          title: title.trim(),
          says,
          facts: facts.map((fact) => fact.says),
        }
        return sent(
          reportProblem({ data: { env, key: keyFor(report), ...report } }),
        )
      }}
      onClose={onClose}
    >
      {children}
      <Field>
        <FieldLabel>What’s wrong</FieldLabel>
        <Input
          maxLength={200}
          value={title}
          placeholder="Such as: refunds look doubled since Monday"
          onChange={(event) => setTitle(event.target.value)}
        />
      </Field>
      <Field>
        <FieldLabel optional>What you saw</FieldLabel>
        <Textarea
          rows={4}
          maxLength={10_000}
          value={says}
          placeholder="Where you saw it, and what you expected instead"
          onChange={(event) => setSays(event.target.value)}
        />
      </Field>
      <AddsToReport
        env={env}
        table={table}
        owner={owner}
        words={[title.trim(), says.trim()].filter(Boolean).join('\n')}
        facts={facts}
        onFacts={setFacts}
      />
      <ReportedAlready env={env} table={table} />
      <Said>
        {children
          ? ''
          : 'Everyone who opens the table sees it until it’s solved. '}
        {owner ? `${ownerName(owner)} looks after the table. ` : ''}You hear
        when it’s solved.
      </Said>
    </SayForm>
  )
}

export function SolveDialog({ open, onClose, ...about }: AskProps) {
  return (
    <SayDialog open={open} onClose={onClose}>
      <SolveForm {...about} onClose={onClose} />
    </SayDialog>
  )
}

function SolveForm({ env, problem, onClose }: Omit<AskProps, 'open'>) {
  const { keyFor } = useRequestKeys()
  const [own, setOwn] = React.useState<string>()
  const written = useWritten(env, solutionSchema, {
    kind: 'write_solution',
    problem_id: problem.id,
  })
  const what = own ?? written.words?.text ?? ''
  const { reporter, signature_needed: signs } = problem
  const signing = useSigning()
  return (
    <SayForm
      title="It’s solved"
      about={problem.title}
      ready={!signs || (signing.allowed && Boolean(what.trim()))}
      verb={signs ? 'Sign and close it' : 'It’s solved'}
      doing="Closing…"
      save={() => {
        const words = {
          what_it_was: what.trim(),
          sign: signs ? problem.version : undefined,
        }
        return sent(
          solveProblem({
            data: { env, id: problem.id, key: keyFor(words), ...words },
          }),
        )
      }}
      onClose={onClose}
    >
      <Field>
        <FieldLabel optional={!signs}>What it was</FieldLabel>
        <Textarea
          rows={4}
          maxLength={signs ? 4000 : 10_000}
          value={what}
          placeholder="What was wrong, and what you did about it"
          onChange={(event) => setOwn(event.target.value)}
        />
        <WrittenBy
          written={written}
          says="Ask phlo wrote this from what was done. Change what isn’t right."
        />
        <FieldDescription>
          {reporter && !reporter.you
            ? `${reporter.name} gets this, and it`
            : 'It'}{' '}
          stays in the table’s History for the next time.
        </FieldDescription>
      </Field>
      {signs ? <SigningNote /> : null}
    </SayForm>
  )
}
