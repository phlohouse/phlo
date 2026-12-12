/** Connect BI tools, SQL clients and engines: pick a tool, copy its values and steps. */
import * as React from 'react'
import {
  CheckIcon,
  CopyIcon,
  ExternalLinkIcon,
  KeyRoundIcon,
  TriangleAlertIcon,
} from 'lucide-react'
import type {
  ConnectClient,
  ConnectEndpoint,
  ConnectPlan,
} from '@/lib/data/api/connect'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'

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

/** One line on what a tool may do once connected, and how safe that is. */
export function accessBadge(endpoint: ConnectEndpoint): {
  label: string
  variant: 'ok' | 'warn' | 'neutral'
} {
  const { sign_in, access, user } = endpoint.credential
  const who = user ? ` as ${user}` : ''
  if (access === 'read' && sign_in !== 'none' && sign_in !== 'file')
    return { label: `Read-only${who}`, variant: 'ok' }
  if (sign_in === 'file')
    return { label: 'Reads the lake files', variant: 'neutral' }
  return {
    label: `${SIGN_IN[sign_in]}${who} · can change data`,
    variant: 'warn',
  }
}

function CopyButton({ value, label }: { value: string; label: string }) {
  const [copied, setCopied] = React.useState(false)
  return (
    <Button
      variant="ghost"
      size="sm"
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

function Callout({
  tone,
  children,
}: {
  tone: 'warn' | 'info'
  children: React.ReactNode
}) {
  return (
    <div
      className={cn(
        'flex gap-2 rounded-lg px-3 py-2 text-[13px]',
        tone === 'warn' ? 'bg-warn-soft text-warn-ink' : 'bg-soft text-text-2',
      )}
    >
      {tone === 'warn' ? (
        <TriangleAlertIcon className="mt-0.5 size-4 shrink-0" />
      ) : null}
      <span>{children}</span>
    </div>
  )
}

function ToolList({
  plan,
  selected,
  onSelect,
}: {
  plan: ConnectPlan
  selected: string | undefined
  onSelect: (name: string) => void
}) {
  const endpoints = Object.fromEntries(
    plan.endpoints.map((endpoint) => [endpoint.name, endpoint]),
  )
  return (
    <aside
      aria-label="Tools"
      className="w-full shrink-0 border-b border-line p-3 lg:w-[300px] lg:overflow-y-auto lg:border-r lg:border-b-0"
    >
      {CATEGORIES.map(({ key, title }) => {
        const clients = plan.clients.filter((client) => client.category === key)
        if (!clients.length) return null
        return (
          <div key={key} className="mb-4">
            <div className="mb-1 px-2 text-xs text-muted-foreground">
              {title} · {clients.length}
            </div>
            {clients.map((client) => (
              <button
                key={client.name}
                type="button"
                aria-current={client.name === selected ? 'true' : undefined}
                onClick={() => onSelect(client.name)}
                className={cn(
                  'mb-0.5 grid w-full cursor-pointer gap-0.5 rounded-lg px-2.5 py-2 text-left hover:bg-raised',
                  client.name === selected && 'bg-soft',
                )}
              >
                <span className="flex items-center gap-2 text-[13.5px]">
                  <span className="min-w-0 flex-1 truncate">
                    {client.title}
                  </span>
                  {client.recipe ? null : (
                    <Badge variant="outline" size="sm">
                      unavailable
                    </Badge>
                  )}
                </span>
                <span className="truncate text-xs text-muted-foreground">
                  {client.recipe
                    ? `through ${endpoints[client.recipe.endpoint]?.title ?? client.recipe.endpoint}`
                    : client.unavailable}
                </span>
              </button>
            ))}
          </div>
        )
      })}
      <div className="mt-2 border-t border-line px-2 pt-3 text-xs text-muted-foreground">
        Endpoints · {plan.endpoints.length}
      </div>
      {plan.endpoints.map((endpoint) => {
        const badge = accessBadge(endpoint)
        return (
          <div key={endpoint.name} className="mt-2 grid gap-1 px-2 text-xs">
            <span className="flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-[13px]">
                {endpoint.title}
              </span>
              <Badge variant={badge.variant} size="sm">
                {endpoint.credential.access === 'read' ? 'read' : 'write'}
              </Badge>
            </span>
            <span className="truncate font-mono text-[11px] text-muted-foreground">
              {endpoint.url}
            </span>
          </div>
        )
      })}
    </aside>
  )
}

function ToolDetail({
  client,
  endpoint,
}: {
  client: ConnectClient
  endpoint: ConnectEndpoint | undefined
}) {
  const recipe = client.recipe
  const badge = endpoint ? accessBadge(endpoint) : null
  return (
    <section
      aria-label={`Connect ${client.title}`}
      className="flex min-w-0 shrink-0 flex-col gap-5 p-5 lg:min-h-0 lg:flex-1 lg:shrink lg:overflow-auto"
    >
      <div className="grid gap-1">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-lg font-medium">{client.title}</h2>
          {endpoint ? (
            <Badge variant="neutral">through {endpoint.title}</Badge>
          ) : null}
          {badge ? <Badge variant={badge.variant}>{badge.label}</Badge> : null}
          {client.docs_url ? (
            <a
              href={client.docs_url}
              target="_blank"
              rel="noreferrer"
              className="ml-auto inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            >
              Tool docs <ExternalLinkIcon className="size-3" />
            </a>
          ) : null}
        </div>
        <p className="text-sm text-muted-foreground">{client.description}</p>
      </div>
      {!recipe ? (
        <Callout tone="info">
          {client.title} cannot connect to this stack: {client.unavailable}.
        </Callout>
      ) : (
        <>
          {endpoint?.warnings.map((warning) => (
            <Callout key={warning} tone="warn">
              {warning}
            </Callout>
          ))}
          {endpoint?.hints.map((hint) => (
            <Callout key={hint} tone="info">
              {hint}
            </Callout>
          ))}
          {recipe.fields.length ? (
            <div>
              <div className="mb-2 text-xs text-muted-foreground">
                Values to enter
              </div>
              <dl className="grid grid-cols-[minmax(110px,max-content)_1fr_auto] items-center gap-x-4 rounded-lg border border-line">
                {recipe.fields.map((field) => (
                  <React.Fragment key={field.label}>
                    <dt className="border-b border-line py-1.5 pl-3 text-[13px] text-text-2 last-of-type:border-0">
                      {field.label}
                    </dt>
                    <dd className="m-0 min-w-0 border-b border-line py-1.5 font-mono text-[12.5px] break-all">
                      {field.value}
                    </dd>
                    <dd className="m-0 border-b border-line pr-1">
                      <CopyButton value={field.value} label={field.label} />
                    </dd>
                  </React.Fragment>
                ))}
              </dl>
            </div>
          ) : null}
          <div>
            <div className="mb-2 text-xs text-muted-foreground">Steps</div>
            <ol className="m-0 grid list-decimal gap-1.5 pl-5 text-[13.5px]">
              {recipe.steps.map((step) => (
                <li key={step}>{step}</li>
              ))}
            </ol>
          </div>
          {recipe.snippet ? (
            <div>
              <div className="mb-2 flex items-center text-xs text-muted-foreground">
                <span>{recipe.snippet_language ?? 'Snippet'}</span>
                <span className="ml-auto">
                  <CopyButton value={recipe.snippet} label="snippet" />
                </span>
              </div>
              <pre className="max-h-96 overflow-auto rounded-lg bg-sunken p-3 font-mono text-xs whitespace-pre">
                {recipe.snippet}
              </pre>
            </div>
          ) : null}
          {recipe.secrets.length ? (
            <Callout tone="info">
              <span className="inline-flex items-start gap-2">
                <KeyRoundIcon className="mt-0.5 size-4 shrink-0" />
                <span>
                  Passwords and keys never leave the project. Values such as{' '}
                  <code className="font-mono">&lt;{recipe.secrets[0]}&gt;</code>{' '}
                  are project secrets: run{' '}
                  <code className="font-mono">
                    phlo connect {client.name} --show-secrets
                  </code>{' '}
                  where the project lives.
                </span>
              </span>
            </Callout>
          ) : null}
          {recipe.notes.length ? (
            <ul className="m-0 grid gap-1 pl-5 text-[13px] text-muted-foreground">
              {recipe.notes.map((note) => (
                <li key={note}>{note}</li>
              ))}
            </ul>
          ) : null}
        </>
      )}
    </section>
  )
}

export function ConnectView({
  plan,
  selected,
  onSelect,
}: {
  plan: ConnectPlan
  selected: string | undefined
  onSelect: (name: string) => void
}) {
  const client = initialTool(plan, selected)
  const endpoint = plan.endpoints.find(
    (item) => item.name === client?.recipe?.endpoint,
  )
  const detail = React.useRef<HTMLDivElement>(null)
  const scrollPending = React.useRef(false)
  // Side by side on wide screens; stacked on narrow ones, where the list is
  // long, so a pick scrolls to the tool's values once they have rendered.
  const select = (name: string) => {
    const media = window.matchMedia as typeof window.matchMedia | undefined
    scrollPending.current = !!media && !media('(min-width: 1024px)').matches
    onSelect(name)
  }
  const shown = client?.name
  React.useEffect(() => {
    if (!scrollPending.current || !shown) return
    scrollPending.current = false
    detail.current?.scrollIntoView({ block: 'start' })
  }, [shown])
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-auto lg:flex-row lg:overflow-hidden">
      <ToolList plan={plan} selected={client?.name} onSelect={select} />
      {client ? (
        <div
          ref={detail}
          className="flex min-w-0 shrink-0 flex-col lg:min-h-0 lg:flex-1 lg:shrink"
        >
          <ToolDetail client={client} endpoint={endpoint} />
        </div>
      ) : (
        <section className="p-5 text-sm text-muted-foreground">
          No tool can connect to this stack.
        </section>
      )}
    </div>
  )
}
