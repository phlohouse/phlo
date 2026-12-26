/** Where people use a tool that is in: its own web page, or a page of Observatory. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { ExternalLinkIcon } from 'lucide-react'
import { buttonVariants } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import type { Tool } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

/** The tool answers on the computer these pages come from, on a port of its own. */
export function useAddress({ port }: Tool) {
  const [address, setAddress] = React.useState<string | null>(null)
  React.useEffect(() => {
    const { protocol, hostname } = window.location
    setAddress(port ? `${protocol}//${hostname}:${port}` : null)
  }, [port])
  return address
}

/** Nothing for a tool that is down, or that only works in the background. */
export function OpenTool({ tool, env }: { tool: Tool; env: Env }) {
  const address = useAddress(tool)
  const to = tool.page
    ? `${tool.page}${tool.page.includes('?') ? '&' : '?'}env=${env}`
    : address
  if (!to || !tool.running || tool.failing) return null
  return (
    <a
      href={to}
      {...(tool.page ? {} : { target: '_blank', rel: 'noreferrer' })}
      className={buttonVariants()}
    >
      {tool.only_package ? 'Add a source' : `Open ${tool.title}`}
      {tool.page ? null : <ExternalLinkIcon aria-hidden />}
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
