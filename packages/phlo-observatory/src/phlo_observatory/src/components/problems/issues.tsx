/** Makes an issue where the team keeps its work, once a package brings a tracker. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import {
  createIssue,
  getIssueDraft,
  getPlaces,
  getTrackers,
} from '@/lib/data/api/issues'
import { issueTextSchema } from '@/lib/data/api/assistant'
import { useRead } from '@/lib/use-read'
import { CommandLine } from '@/components/activity/command-line'
import { SayDialog, SayForm } from '@/components/assets/say-form'
import { WrittenBy, useWritten } from '@/components/problems/written'
import { problemPlace } from '@/components/problems/line'
import {
  problemKey,
  readProblemsAgain,
  useProblemOfReason,
  useRequestKeys,
} from '@/components/problems/use-problem'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input, Textarea } from '@/components/ui/input'
import { Said } from '@/components/ui/notice'
import { Ready } from '@/components/ui/ready'
import { Select } from '@/components/ui/select'
import type { IssueDraft, Tracker } from '@/lib/data/api/issues'
import type { Env } from '@/lib/data/types'
import type { Problem } from '@/lib/data/api/problems'

/** The trackers that installed packages bring. Few change while a page is open. */
export function useTrackers(env: Env, enabled: boolean) {
  const { value } = useRead(
    ['issue-trackers', env],
    () => getTrackers({ data: { env } }),
    enabled,
    { withPage: false },
  )
  return value?.items ?? []
}

/** Where it goes: as it was, or the usual place of the first tracker, until somebody picks. */
export function useWhere(
  env: Env,
  trackers: Array<Tracker>,
  was?: { tracker: string | null; place: string | null } | null,
) {
  const [name, setName] = React.useState(was?.tracker ?? undefined)
  const [picked, setPicked] = React.useState(was?.place ?? undefined)
  const tracker =
    trackers.find((one) => one.name === name) ??
    trackers.find(({ needs }) => !needs) ??
    trackers.at(0)
  const places = useRead(
    ['issue-places', env, tracker?.name],
    () => getPlaces({ data: { env, tracker: tracker?.name ?? '' } }),
    Boolean(tracker && !tracker.needs),
    { withPage: false },
  )
  return {
    tracker,
    trackers,
    places,
    place: picked ?? places.value?.items.at(0)?.id,
    setTracker: (next: string) => {
      setName(next)
      setPicked(undefined)
    },
    setPlace: setPicked,
  }
}

export function WhereFields({
  where: { tracker, trackers, places, place, setTracker, setPlace },
}: {
  where: ReturnType<typeof useWhere>
}) {
  if (!tracker) return null
  return (
    <>
      {trackers.length > 1 ? (
        <Field>
          <FieldLabel>Tracker</FieldLabel>
          <Select
            aria-label="Tracker"
            value={tracker.name}
            onValueChange={setTracker}
            options={trackers.map(({ name, title }) => ({
              value: name,
              label: title,
            }))}
          />
        </Field>
      ) : null}
      {tracker.needs ? (
        <Needs tracker={tracker} />
      ) : (
        <Ready read={places} lines={1}>
          {({ items }) =>
            items.length ? (
              <Field>
                <FieldLabel>Where</FieldLabel>
                <Select
                  aria-label="Where"
                  value={place}
                  onValueChange={setPlace}
                  options={items.map(({ id, label }) => ({ value: id, label }))}
                />
              </Field>
            ) : (
              <Said tone="bad">
                {tracker.title} has no place that phlo’s account can make issues
                in.
              </Said>
            )
          }
        </Ready>
      )}
    </>
  )
}

const Needs = ({ tracker }: { tracker: Tracker }) => (
  <>
    <Said>
      {tracker.needs} It’s described in{' '}
      <a
        href="https://phlohouse.com/docs/guides/make-issues"
        target="_blank"
        rel="noreferrer"
      >
        Make issues from phlo
      </a>
      .
    </Said>
    {tracker.missing_secrets.map((name) => (
      <CommandLine key={name} command={`phlo secrets set ${name}`} />
    ))}
  </>
)

/** The button on a problem, for as long as it is open and has no issue. */
export function CreateIssue({ env, problem }: { env: Env; problem: Problem }) {
  const { allowed } = useActionPermission('v1_problem_issue_create')
  const wanted = allowed && !problem.issue && !problem.ended_at
  const trackers = useTrackers(env, wanted)
  const [open, setOpen] = React.useState(false)
  if (!wanted || !trackers.length) return null
  const onClose = () => setOpen(false)
  return (
    <>
      <Button variant="outline" onClick={() => setOpen(true)}>
        Create issue
      </Button>
      <SayDialog open={open} onClose={onClose} wide>
        <IssueForm
          env={env}
          problem={problem}
          trackers={trackers}
          onClose={onClose}
        />
      </SayDialog>
    </>
  )
}

/** The same for what loads fail for, once phlo has noted it. */
export function CreateIssueFor({ env, reason }: { env: Env; reason: string }) {
  const { value: problem } = useProblemOfReason(env, reason)
  return problem ? <CreateIssue env={env} problem={problem} /> : null
}

const onlyHere = new Set(['localhost', '127.0.0.1', '[::1]'])

/** The problem's own address, where others can open it too. */
function useAddress(problem: Problem, env: Env) {
  const router = useRouter()
  if (onlyHere.has(window.location.hostname)) return ''
  const { href } = router.buildLocation(problemPlace(problem.id, env))
  return `\n\nIn phlo: ${window.location.origin}${href}`
}

/** What the issue says: phlo's own words, then Flo's, and always what someone typed. */
function useText(env: Env, problem: Problem) {
  const address = useAddress(problem, env)
  const draft = useRead(
    problemKey(env, problem.id, 'issue'),
    () => getIssueDraft({ data: { env, id: problem.id } }),
    true,
    { withPage: false },
  )
  const [changed, setChanged] = React.useState<Partial<IssueDraft>>({})
  const written = useWritten(env, issueTextSchema, {
    kind: 'write_issue',
    problem_id: problem.id,
  })
  const start = written.words ?? draft.value
  return {
    draft,
    written,
    title: changed.title ?? start?.title ?? '',
    text: changed.text ?? `${start?.text ?? ''}${address}`,
    change: (now: Partial<IssueDraft>) => setChanged({ ...changed, ...now }),
  }
}

function IssueForm({
  env,
  problem,
  trackers,
  onClose,
}: {
  env: Env
  problem: Problem
  trackers: Array<Tracker>
  onClose: () => void
}) {
  const { keyFor } = useRequestKeys()
  const where = useWhere(env, trackers)
  const { draft, written, title, text, change } = useText(env, problem)
  const { tracker, place } = where
  return (
    <SayForm
      title="Create an issue"
      about={trackers.length > 1 ? problem.title : `In ${tracker?.title}`}
      ready={Boolean(
        draft.value && title.trim() && place && tracker && !tracker.needs,
      )}
      verb="Create issue"
      doing="Creating it…"
      save={async () => {
        if (!tracker || !place) return null
        const issue = { tracker: tracker.name, place, title, text }
        await createIssue({
          data: { env, id: problem.id, key: keyFor(issue), ...issue },
        })
        await readProblemsAgain()
        return null
      }}
      onClose={onClose}
    >
      <WhereFields where={where} />
      {tracker?.needs ? null : (
        <Ready read={draft} lines={6}>
          {({ holds }) => (
            <>
              <Field>
                <FieldLabel>Title</FieldLabel>
                <Input
                  maxLength={250}
                  value={title}
                  onChange={(event) => change({ title: event.target.value })}
                />
              </Field>
              <Field>
                <FieldLabel>What it says</FieldLabel>
                <Textarea
                  rows={9}
                  maxLength={50_000}
                  value={text}
                  onChange={(event) => change({ text: event.target.value })}
                />
                <WrittenBy
                  written={written}
                  says="Flo wrote this from the failure and its notes. Read it before you create the issue."
                />
                <FieldDescription>
                  {written.words
                    ? 'It holds what went wrong and the names of tables, and no rows.'
                    : holds}{' '}
                  {tracker?.readers}
                </FieldDescription>
              </Field>
            </>
          )}
        </Ready>
      )}
    </SayForm>
  )
}
