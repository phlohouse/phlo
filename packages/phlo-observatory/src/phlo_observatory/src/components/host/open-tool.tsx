/** Where people use a tool that is in: its own web page, or a page of Observatory. */
import { Link, getRouteApi } from '@tanstack/react-router'
import { ExternalLinkIcon } from 'lucide-react'
import { buttonVariants } from '@/components/ui/button'
import { Notice, Said } from '@/components/ui/notice'
import { shutWords, useWebPages } from '@/lib/web-pages'
import type { Tool } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

/** The web page of a service, once it has one that this browser can find. */
export function useWebPage(service: string) {
  const { services } = getRouteApi('/_app').useLoaderData()
  return useWebPages(services).find((page) => page.service === service)
}

/** Opens the web page of a service. Nothing for one that has none, or that is down. */
export function OpenWebPage({
  service,
  quiet = false,
}: {
  service: string
  /** Something else beside it matters more. */
  quiet?: boolean
}) {
  const page = useWebPage(service)
  if (page?.shut === 'elsewhere') return <Said>{shutWords(page)}</Said>
  if (!page?.address || page.shut) return null
  return (
    <a
      href={page.address}
      target="_blank"
      rel="noreferrer"
      className={buttonVariants({ variant: quiet ? 'outline' : 'default' })}
    >
      Open {page.title}
      <ExternalLinkIcon aria-hidden />
    </a>
  )
}

/** What to do in it first, and the password that it asks for. */
export function FirstStep({ service, env }: { service: string; env: Env }) {
  const page = useWebPage(service)
  if (!page || page.shut || !(page.first || page.password)) return null
  return (
    <p className="m-0 flex shrink-0 flex-wrap gap-x-3 border-b border-line px-3 py-1.5 text-[13px] text-muted-foreground">
      {page.first}
      {page.password ? (
        <Link
          to="/passwords"
          search={{ env, pick: page.password }}
          className="underline"
        >
          See its password
        </Link>
      ) : null}
    </p>
  )
}

/** Nothing for a tool that is down, or that only works in the background. */
export function OpenTool({ tool, env }: { tool: Tool; env: Env }) {
  if (!tool.running || tool.failing) return null
  if (!tool.page) return <OpenWebPage service={tool.service} />
  return (
    <a
      href={`${tool.page}${tool.page.includes('?') ? '&' : '?'}env=${env}`}
      className={buttonVariants()}
    >
      {tool.page.startsWith('/sources') ? 'Add a source' : `Open ${tool.title}`}
    </a>
  )
}

export function ToolDown({ tool, env }: { tool: Tool; env: Env }) {
  if (!tool.added || (tool.running && !tool.failing)) return null
  return (
    <Notice tone={tool.failing ? 'bad' : 'warn'} strip>
      {tool.failing
        ? `Its service ${tool.service} keeps stopping, or is not healthy.`
        : `It is in the project, but its service ${tool.service} is down.`}{' '}
      <Link to="/logs" search={{ env, service: tool.service }}>
        Its log
      </Link>{' '}
      says why.
    </Notice>
  )
}
