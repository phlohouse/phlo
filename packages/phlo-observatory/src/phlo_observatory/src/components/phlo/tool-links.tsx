/** The tools that have a web page of their own, one click away from every page. */
import { Link } from '@tanstack/react-router'
import { Columns2Icon, ExternalLinkIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Heading } from '@/components/ui/heading'
import { StateMark } from '@/components/ui/marks'
import { usePanes } from '@/lib/panes/context'
import { shutWords } from '@/lib/web-pages'
import { cn } from '@/lib/utils'
import type { Env } from '@/lib/data/types'
import type { WebPage } from '@/lib/web-pages'

/** The page of Observatory that shows a tool. */
export const insideHref = (env: Env, { service }: WebPage) =>
  `/open/${encodeURIComponent(service)}?env=${encodeURIComponent(env)}`

export function ToolLinks({
  env,
  tools,
  className,
}: {
  env: Env
  tools: Array<WebPage>
  /** How a line of the menu looks. */
  className: string
}) {
  if (!tools.length) return null
  return (
    <section aria-labelledby="tools-heading">
      <Heading
        level={2}
        size="label"
        id="tools-heading"
        className="px-2.5 pb-1"
      >
        Open a tool
      </Heading>
      <ul className="m-0 list-none p-0">
        {tools.map((tool) => (
          <li key={tool.service} className="group/tool relative">
            {tool.shut || !tool.address ? (
              <Shut env={env} tool={tool} className={className} />
            ) : (
              <Opens
                env={env}
                tool={tool}
                address={tool.address}
                className={className}
              />
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

function Opens({
  env,
  tool,
  address,
  className,
}: {
  env: Env
  tool: WebPage
  address: string
  className: string
}) {
  const panes = usePanes()
  const beside = tool.inside && panes?.hasRoom
  return (
    <>
      <a
        href={address}
        target="_blank"
        rel="noreferrer"
        title={tool.first ?? undefined}
        onClick={(event) => {
          if (!event.altKey || !beside) return
          // The browser would download the page.
          event.preventDefault()
          panes.openBeside(insideHref(env, tool))
        }}
        className={className}
      >
        <span className="min-w-0 truncate">{tool.title}</span>
        <ExternalLinkIcon
          aria-label="Opens in a new tab"
          className={cn(
            'ml-auto size-3.5 shrink-0 text-text-3',
            beside &&
              'group-focus-within/tool:invisible group-hover/tool:invisible',
          )}
        />
      </a>
      {beside ? (
        <Button
          variant="ghost"
          size="icon-sm"
          aria-label={`Open ${tool.title} beside this page`}
          title="Open it beside this page"
          onClick={() => panes.openBeside(insideHref(env, tool))}
          className="absolute top-1/2 right-1 -translate-y-1/2 opacity-0 group-focus-within/tool:opacity-100 group-hover/tool:opacity-100"
        >
          <Columns2Icon />
        </Button>
      ) : null}
    </>
  )
}

/** Leads to where someone can start it, or see why it is down. */
function Shut({
  env,
  tool,
  className,
}: {
  env: Env
  tool: WebPage
  className: string
}) {
  const words = shutWords(tool)
  return (
    <Link
      to="/services"
      search={{ env, pick: tool.service }}
      title={words ?? undefined}
      className={cn(className, 'text-text-3')}
    >
      <span className="min-w-0 truncate">{tool.title}</span>
      <span className="ml-auto flex items-center">
        <StateMark
          tone={
            tool.shut === 'down'
              ? 'bad'
              : tool.shut === 'starting'
                ? 'warn'
                : 'none'
          }
        />
        <span className="sr-only">{words}</span>
      </span>
    </Link>
  )
}
