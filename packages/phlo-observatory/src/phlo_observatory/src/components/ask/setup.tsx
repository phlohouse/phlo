/** Setting up who answers: a model on the lakehouse's computer, or a company's. */
import * as React from 'react'
import { useRouter } from '@tanstack/react-router'
import {
  companyModelsSchema,
  getAssistantChoices,
} from '@/lib/data/api/assistant'
import {
  companyOf,
  havingNoChat,
  modelHere,
  tooSmall,
  turningOff,
  usingCompany,
  usingModelHere,
} from '@/lib/assistant-setup'
import { isOver } from '@/lib/data/api/host'
import { size } from '@/lib/table-facts'
import { useHostJob } from '@/lib/use-host-job'
import { readAgain, useRead } from '@/lib/use-read'
import { sentence } from '@/lib/words'
import { useAssistant } from '@/components/ask/assistant'
import { HostChangeDialog } from '@/components/host/change-dialog'
import { NotSeen } from '@/components/host/not-seen'
import { Button } from '@/components/ui/button'
import { CheckLine, OptionCard, RadioGroup } from '@/components/ui/checkbox'
import {
  Dialog,
  DialogBody,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Notice, Said } from '@/components/ui/notice'
import { Select } from '@/components/ui/select'
import type { CompanyForm } from '@/lib/assistant-setup'
import type {
  AssistantChoices,
  Company,
  ModelsHere,
} from '@/lib/data/api/assistant'
import type { HostJob } from '@/lib/data/api/host'
import type { Env } from '@/lib/data/types'

/** What someone came to do: choose who writes and drafts, only the chat, or neither. */
export const setupSteps = ['use', 'chat', 'off'] as const
export type SetupStep = (typeof setupSteps)[number]

export function useAssistantChoices(env: Env, enabled = true) {
  return useRead(
    ['assistant-choices', env],
    () => getAssistantChoices({ data: { env } }),
    enabled,
  )
}

const titles = {
  use: 'Set up Ask phlo',
  chat: 'Set up the chat',
  off: 'Turn Ask phlo off',
}

export function SetupDialog({
  env,
  step,
  onClose,
}: {
  env: Env
  step: SetupStep
  onClose: () => void
}) {
  const read = useAssistantChoices(env)
  const router = useRouter()
  // The page shows the new state once this is done, and the one from before is meant here.
  const [seen, setSeen] = React.useState<AssistantChoices | null>(null)
  const now = read.value?.result ?? null
  const waits = !seen && !now
  React.useEffect(() => {
    if (!seen && now) setSeen(now)
  }, [seen, now])
  React.useEffect(() => {
    if (!waits) return
    const timer = window.setInterval(() => void router.invalidate(), 1500)
    return () => window.clearInterval(timer)
  }, [waits, router])
  const choices = seen ?? now
  if (choices)
    return (
      <Steps
        env={env}
        step={step}
        choices={choices}
        helperRuns={read.value?.helper.running ?? false}
        onClose={onClose}
      />
    )
  return (
    <Dialog open onOpenChange={(open) => (open ? undefined : onClose())}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{titles[step]}</DialogTitle>
        </DialogHeader>
        <DialogBody>
          {read.error ? (
            <Notice tone="bad">{read.error}</Notice>
          ) : read.value ? (
            <NotSeen what="what this computer can run" look={read.value} />
          ) : read.pending ? (
            <Said>Looking at what this computer can run.</Said>
          ) : (
            <Said>An admin can set this up.</Said>
          )}
        </DialogBody>
      </DialogContent>
    </Dialog>
  )
}

const here = 'here'
const nobody = 'nobody'

/** Whether a server of one's own writes SQL and drafts now. */
const isHere = ({ writer, companies }: AssistantChoices) =>
  writer !== null && !companyOf(companies, writer.provider)

/** Who is chosen when the dialog opens: whoever answers now, or else the first one. */
function startsWith(step: 'use' | 'chat', choices: AssistantChoices) {
  const { companies, enabled, writer, chat } = choices
  const now = enabled ? (step === 'chat' ? chat : writer) : null
  if (now && companyOf(companies, now.provider)) return now.provider
  return step === 'use' && choices.here ? here : (companies[0]?.name ?? here)
}

/** What every page shows about it, after a change. */
function readAllAgain(env: Env) {
  for (const part of ['assistant', 'assistant-now', 'assistant-choices'])
    void readAgain(part, env)
}

/** The company that answers in the chat now. */
const chatAt = ({ enabled, chat, companies }: AssistantChoices) =>
  enabled && chat ? (companyOf(companies, chat.provider)?.title ?? null) : null

/** One dialog after the other, up to the open chat. */
function Steps({
  step: first,
  ...given
}: {
  env: Env
  step: SetupStep
  choices: AssistantChoices
  helperRuns: boolean
  onClose: () => void
}) {
  const [step, setStep] = React.useState(first)
  const router = useRouter()
  const shared = {
    ...given,
    onDone: () => {
      readAllAgain(given.env)
      void router.invalidate()
    },
  }
  if (step === 'off') return <TurnOff {...shared} />
  return (
    <Step
      key={step}
      step={step}
      second={step !== first}
      onChat={() => setStep('chat')}
      {...shared}
    />
  )
}

type Shared = {
  env: Env
  choices: AssistantChoices
  helperRuns: boolean
  onClose: () => void
  onDone: () => void
}

function TurnOff({ choices, ...shared }: Shared) {
  const [deletes, setDeletes] = React.useState(false)
  return (
    <HostChangeDialog {...shared} change={turningOff(deletes)}>
      {isHere(choices) ? (
        <CheckLine checked={deletes} onCheckedChange={setDeletes}>
          Delete the model from this computer too
        </CheckLine>
      ) : null}
    </HostChangeDialog>
  )
}

const Nth = ({ nth }: { nth: 1 | 2 }) => (
  <p className="m-0 text-[12.5px] text-muted-foreground">
    {nth === 1
      ? 'Step 1 of 2: SQL and drafts. The chat comes next.'
      : 'Step 2 of 2: the chat.'}
  </p>
)

/** What to do once someone answers: set up the chat, or open it. */
function Next({
  hasChat,
  onChat,
  onClose,
}: {
  hasChat: boolean
  onChat: () => void
  onClose: () => void
}) {
  const { setOpen } = useAssistant()
  return hasChat ? (
    <Button
      onClick={() => {
        onClose()
        setOpen(true)
      }}
    >
      Open the chat
    </Button>
  ) : (
    <Button onClick={onChat}>Next: set up the chat</Button>
  )
}

/** What the choice does. */
function changeOf(
  step: 'use' | 'chat',
  choices: AssistantChoices,
  form: CompanyForm,
  model: string,
) {
  if (form.company === nobody) return havingNoChat
  if (form.company === here && choices.here)
    return usingModelHere(choices.here, model, chatAt(choices))
  const title = companyOf(choices.companies, form.company)?.title
  return usingCompany(form, title ?? form.company, step === 'chat')
}

/** Whether everything is chosen that the change needs. */
function isReady(
  who: string,
  picked: ModelsHere | null,
  model: string,
  form: CompanyForm,
) {
  if (who === nobody) return true
  return picked ? !tooSmall(picked, model).disk : form.model !== ''
}

function Step({
  env,
  step,
  second,
  choices,
  helperRuns,
  onChat,
  onClose,
  onDone,
}: Shared & {
  step: 'use' | 'chat'
  /** It follows on choosing who writes SQL. */
  second: boolean
  onChat: () => void
}) {
  const { companies } = choices
  const [who, setWho] = React.useState(() => startsWith(step, choices))
  const [model, setModel] = React.useState(choices.here?.suggests ?? '')
  const [form, setForm] = React.useState<CompanyForm>({
    company: '',
    key: '',
    model: '',
  })
  const company = companyOf(companies, who)

  const picked = who === here ? choices.here : null
  const chat = chatAt(choices)
  return (
    <HostChangeDialog
      env={env}
      helperRuns={helperRuns}
      onClose={onClose}
      onDone={onDone}
      next={
        who === nobody ? undefined : (
          <Next hasChat={!picked || !!chat} onChat={onChat} onClose={onClose} />
        )
      }
      change={changeOf(step, choices, { ...form, company: who }, model)}
      ready={isReady(who, picked, model, form)}
    >
      <div className="flex flex-col gap-3">
        {second || (picked && !chat) ? <Nth nth={second ? 2 : 1} /> : null}
        <Who
          step={step}
          choices={choices}
          value={who}
          onChange={(next) => {
            setWho(next)
            setForm({ company: next, key: '', model: '' })
          }}
        />
        {picked ? (
          <ModelHere here={picked} model={model} onChange={setModel} />
        ) : company ? (
          <CompanyFields
            key={company.name}
            env={env}
            company={company}
            form={form}
            helperRuns={helperRuns}
            onChange={setForm}
          />
        ) : null}
      </div>
    </HostChangeDialog>
  )
}

function Who({
  step,
  choices,
  value,
  onChange,
}: {
  step: SetupStep
  choices: AssistantChoices
  value: string
  onChange: (value: string) => void
}) {
  const { here: there, companies } = choices
  const label =
    step === 'chat' ? 'Who answers in the chat' : 'Who writes SQL and drafts'
  return (
    <div className="flex flex-col gap-1.5">
      <span className="text-[13.5px] font-medium">{label}</span>
      <RadioGroup
        aria-label={label}
        value={value}
        onValueChange={(next) => onChange(String(next))}
        className="flex-col flex-nowrap"
      >
        {step === 'use' && there ? (
          <OptionCard
            value={here}
            title="A model on this computer"
            hint="Free, and nothing leaves it. It writes SQL and drafts, and has no chat."
          />
        ) : null}
        {companies.map(({ name, title }) => (
          <OptionCard
            key={name}
            value={name}
            title={title}
            hint={
              step === 'chat'
                ? `Needs a key from ${title}. What people type goes there.`
                : `Needs a key from ${title}. It answers in the chat too.`
            }
          />
        ))}
        {step === 'chat' && chatAt(choices) && isHere(choices) ? (
          <OptionCard
            value={nobody}
            title="Nobody"
            hint="There is no chat, and nothing leaves this computer."
          />
        ) : null}
      </RadioGroup>
      {step === 'chat' ? (
        <p className="m-0 text-[12.5px] leading-snug text-muted-foreground">
          The small models that run on one computer often answer in a chat
          without looking anything up, so phlo only has the chat with a
          company’s.
        </p>
      ) : null}
    </div>
  )
}

function ModelHere({
  here: there,
  model,
  onChange,
}: {
  here: ModelsHere
  model: string
  onChange: (model: string) => void
}) {
  const { disk, memory } = tooSmall(there, model)
  return (
    <>
      <Field>
        <FieldLabel>Which model</FieldLabel>
        <Select
          aria-label="Which model"
          value={model}
          onValueChange={onChange}
          options={there.models.map((one) => ({
            value: one.name,
            label: `${one.title}, ${one.here ? 'here already' : size(one.download_bytes)}${one.name === there.suggests ? ', suits your tables best' : ''}`,
          }))}
        />
        <FieldDescription>{modelHere(there, model).about}</FieldDescription>
      </Field>
      {disk ? <Notice tone="bad">{disk}</Notice> : null}
      {memory ? <Notice tone="warn">{memory}</Notice> : null}
    </>
  )
}

function KeyPage({ title, page }: { title: string; page: string }) {
  return page ? (
    <>
      <a href={page} target="_blank" rel="noreferrer">
        Make a key at {title}
      </a>
      .{' '}
    </>
  ) : null
}

function whyNot(job: HostJob | null, models: Array<string> | null) {
  if (job && isOver(job) && job.state !== 'done') return job.said
  return models?.length === 0 ? 'This key opens no models.' : null
}

/** The key first, and then the models it opens. */
function CompanyFields({
  env,
  company: { name, title, key_page, has_key },
  form,
  helperRuns,
  onChange,
}: {
  env: Env
  company: Company
  form: CompanyForm
  helperRuns: boolean
  onChange: (form: CompanyForm) => void
}) {
  const [models, setModels] = React.useState<Array<string> | null>(null)
  const { job, busy, error, ask, startOver } = useHostJob(env, (over) => {
    const found = companyModelsSchema.safeParse(over.result)
    if (over.state !== 'done' || !found.success) return
    setModels(found.data.models)
    onChange({
      ...form,
      model: found.data.suggests || (found.data.models[0] ?? ''),
    })
  })
  const key = form.key.trim()
  const trouble = error ?? whyNot(job, models)
  return (
    <>
      <Field>
        <FieldLabel optional={has_key}>Key from {title}</FieldLabel>
        <div className="flex gap-2">
          <Input
            type="password"
            autoComplete="new-password"
            placeholder={has_key ? 'The one that the project has' : undefined}
            value={form.key}
            onChange={(event) => {
              startOver()
              setModels(null)
              onChange({ ...form, key: event.target.value, model: '' })
            }}
          />
          <Button
            variant="outline"
            disabled={busy || !helperRuns || !(key || has_key)}
            onClick={() =>
              void ask({
                kind: 'assistant.models',
                details: { company: name, ...(key ? { key } : {}) },
              })
            }
          >
            {busy ? 'Trying it' : 'Try the key'}
          </Button>
        </div>
        <FieldDescription>
          <KeyPage title={title} page={key_page} />
          phlo keeps it with the project’s passwords.
        </FieldDescription>
      </Field>
      {trouble ? <Notice tone="bad">{sentence(trouble)}</Notice> : null}
      {models?.length ? (
        <Field>
          <FieldLabel>Which model</FieldLabel>
          <Select
            aria-label="Which model"
            value={form.model}
            onValueChange={(model) => onChange({ ...form, model })}
            options={models.map((model) => ({ value: model, label: model }))}
          />
        </Field>
      ) : null}
    </>
  )
}
