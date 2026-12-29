/** Connect BI tools, SQL clients and engines: pick a tool, copy its values and steps. */
import * as React from 'react'
import { CheckIcon, CopyIcon, ExternalLinkIcon } from 'lucide-react'
import { CommandLine } from '@/components/activity/command-line'
import { Mono } from '@/components/phlo/status'
import { Button, buttonVariants } from '@/components/ui/button'
import { FactStrip, Facts } from '@/components/ui/facts'
import { StateMark } from '@/components/ui/marks'
import { Said } from '@/components/ui/notice'
import {
  Block,
  Line,
  Lines,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
  Split,
  usePicked,
} from '@/components/ui/split'
import type { MarkTone } from '@/components/ui/marks'
import type { Steps } from '@/components/activity/cause'
import type {
  ConnectClient,
  ConnectEndpoint,
  ConnectPlan,
} from '@/lib/data/api/connect'

const CATEGORIES: Array<{ key: ConnectClient['category']; title: string }> = [
  { key: 'bi', title: 'BI tools' },
  { key: 'sql', title: 'SQL clients' },
  { key: 'engine', title: 'Engines' },
]

const SIGN_IN: Record<ConnectEndpoint['credential']['sign_in'], string> = {
  none: 'No sign-in',
  password: 'Password',
  token: 'Bearer token',
  access_key: 'Access key',
  file: 'File access',
}

/** The tool a page opens on: the one asked for, else the first that can connect. */
export function initialTool(
  plan: ConnectPlan,
  requested: string | undefined,
): ConnectClient | undefined {
  return (
    plan.clients.find((client) => client.name === requested) ??
    plan.clients.find((client) => client.recipe) ??
    plan.clients[0]
  )
}

/** What a tool may do once it is connected, and how safe that is. */
export function accessOf(endpoint: ConnectEndpoint): {
  says: string
  tone: MarkTone
} {
  const { sign_in, access, user } = endpoint.credential
  const who = user ? ` as ${user}` : ''
  if (sign_in === 'file')
    return { says: 'Reads the lakehouse’s files', tone: 'none' }
  if (access === 'read') return { says: `Only read${who}`, tone: 'ok' }
  return {
    says: `Read and change data${who} (${SIGN_IN[sign_in].toLowerCase()})`,
    tone: 'warn',
  }
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = React.useState(false)
  return (
    <Button
      variant="ghost"
      size="icon-sm"
      aria-label={`Copy ${label}`}
      onClick={() => {
        void navigator.clipboard.writeText(value).then(() => {
          setCopied(true)
          window.setTimeout(() => setCopied(false), 1500)
        })
      }}
    >
      {copied ? <CheckIcon /> : <CopyIcon />}
    </Button>
  )
}

function ToolList({
  plan,
  picked,
  onSelect,
}: {
  plan: ConnectPlan
  picked: string | undefined
  onSelect: (name: string) => void
}) {
  const titles = new Map(plan.endpoints.map(({ name, title }) => [name, title]))
  return (
    <>
      {CATEGORIES.map(({ key, title }) => {
        const clients = plan.clients.filter((client) => client.category === key)
        return clients.length ? (
          <React.Fragment key={key}>
            <ListStrip title={title}>{clients.length}</ListStrip>
            <PickLines label={title}>
              {clients.map(({ name, title: tool, recipe, unavailable }) => (
                <PickLine
                  key={name}
                  mark={<StateMark tone={recipe ? 'ok' : 'none'} />}
                  title={tool}
                  picked={name === picked}
                  onPick={() => onSelect(name)}
                >
                  {recipe
                    ? `Through ${titles.get(recipe.endpoint) ?? recipe.endpoint}`
                    : `Can’t connect: ${unavailable}`}
                </PickLine>
              ))}
            </PickLines>
          </React.Fragment>
        ) : null
      })}
      <ListStrip title="Where they connect">{plan.endpoints.length}</ListStrip>
      <Lines label="Where they connect" lined>
        {plan.endpoints.map((endpoint) => (
          <Line
            key={endpoint.name}
            aside={
              <span className="font-mono text-[12px]" title={endpoint.url}>
                {endpoint.url}
              </span>
            }
          >
            {endpoint.title}
          </Line>
        ))}
      </Lines>
    </>
  )
}

function ToolDetail({
  client,
  endpoint,
  ...steps
}: Steps & {
  client: ConnectClient
  endpoint: ConnectEndpoint | undefined
}) {
  const { recipe } = client
  const access = endpoint ? accessOf(endpoint) : null
  return (
    <>
      <PickHeader
        title={client.title}
        {...steps}
        actions={
          client.docs_url ? (
            <a
              href={client.docs_url}
              target="_blank"
              rel="noreferrer"
              className={buttonVariants({ variant: 'outline' })}
            >
              <ExternalLinkIcon /> Its documentation
            </a>
          ) : null
        }
      >
        {client.description}
      </PickHeader>
      {recipe ? (
        <>
          {endpoint && access ? (
            <FactStrip
              items={[
                ['Connects to', endpoint.title],
                [
                  'What it may do',
                  <span key="access" className="flex items-center gap-2">
                    <StateMark tone={access.tone} />
                    {access.says}
                  </span>,
                ],
              ]}
            />
          ) : null}
          <Recipe client={client} recipe={recipe} endpoint={endpoint} />
        </>
      ) : (
        <ListPad>
          <Said tone="warn">
            {client.title} can’t connect to this stack: {client.unavailable}.
          </Said>
          {client.advice ? <Said>{client.advice}</Said> : null}
        </ListPad>
      )}
    </>
  )
}

function Recipe({
  client,
  recipe,
  endpoint,
}: {
  client: ConnectClient
  recipe: NonNullable<ConnectClient['recipe']>
  endpoint: ConnectEndpoint | undefined
}) {
  const said = [...(endpoint?.hints ?? []), ...recipe.notes]
  return (
    <>
      {endpoint?.warnings.map((warning) => (
        <Said
          key={warning}
          tone="warn"
          className="border-b border-line px-3 py-1.5"
        >
          {warning}
        </Said>
      ))}
      {recipe.fields.length ? (
        <Block title="What to fill in">
          <Facts
            keyWidth={130}
            className="items-center gap-y-0"
            items={recipe.fields.map((field) => [
              field.label,
              <span key={field.label} className="flex items-center gap-1.5">
                <Mono className="min-w-0 text-[12.5px]">{field.value}</Mono>
                <CopyButton value={field.value} label={field.label} />
              </span>,
            ])}
          />
        </Block>
      ) : null}
      <Block title="What to do">
        <ol className="m-0 flex list-decimal flex-col gap-1 pl-5">
          {recipe.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      </Block>
      {recipe.snippet ? (
        <Block
          title={recipe.snippet_language ?? 'To copy'}
          aside={<CopyButton value={recipe.snippet} label="snippet" />}
        >
          <pre className="m-0 max-h-96 overflow-auto rounded-md bg-sunken p-2 font-mono text-[12.5px] whitespace-pre">
            {recipe.snippet}
          </pre>
        </Block>
      ) : null}
      {recipe.secrets.length ? (
        <Block title="Passwords and keys">
          <Said>
            They stay in the project. Only the lakehouse’s own computer can show{' '}
            <code className="font-mono">&lt;{recipe.secrets[0]}&gt;</code> and
            the others:
          </Said>
          <CommandLine command={`phlo connect ${client.name} --show-secrets`} />
        </Block>
      ) : null}
      {said.length ? (
        <Block title="Good to know">
          <ul className="m-0 flex list-disc flex-col gap-1 pl-5 text-text-3">
            {said.map((note) => (
              <li key={note}>{note}</li>
            ))}
          </ul>
        </Block>
      ) : null}
    </>
  )
}

export function ConnectView({
  plan,
  selected,
  onSelect,
}: {
  plan: ConnectPlan
  selected: string | undefined
  onSelect: (name: string | undefined) => void
}) {
  const ordered = CATEGORIES.flatMap(({ key }) =>
    plan.clients.filter(({ category }) => category === key),
  )
  const picking = usePicked(
    ordered,
    ({ name }) => name,
    initialTool(plan, selected)?.name,
    onSelect,
  )
  const client = picking.row
  return (
    <Split
      name="connect"
      picked={selected !== undefined}
      list={<ToolList plan={plan} picked={client?.name} onSelect={onSelect} />}
      detail={
        client ? (
          <ToolDetail
            key={client.name}
            client={client}
            endpoint={plan.endpoints.find(
              ({ name }) => name === client.recipe?.endpoint,
            )}
            previous={picking.previous}
            next={picking.next}
            onBack={() => onSelect(undefined)}
          />
        ) : undefined
      }
    />
  )
}
