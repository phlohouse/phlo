/** Where people use a tool that is in: its own web page, or a page of Observatory. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { ExternalLinkIcon } from 'lucide-react'
import { buttonVariants } from '@/components/ui/button'
import { SideSection } from '@/components/ui/side'
import type { Tool } from '@/lib/data/api/tools'
import type { Env } from '@/lib/data/types'

/** The tool answers on the computer these pages come from, on a port of its own. */
function useAddress(port: number | null) {
  const [address, setAddress] = React.useState<string | null>(null)
  React.useEffect(() => {
    const { protocol, hostname } = window.location
    setAddress(port ? `${protocol}//${hostname}:${port}` : null)
  }, [port])
  return address
}

export function OpenTool({ tool, env }: { tool: Tool; env: Env }) {
  const address = useAddress(tool.port)
  const to = tool.page ? `${tool.page}?env=${env}` : address
  if (tool.failing || !tool.running)
    return (
      <SideSection title={tool.failing ? 'It is failing' : 'It is not running'}>
        <p className="m-0 text-text-2">
          {tool.failing
            ? `Its service ${tool.service} keeps stopping, or is not healthy.`
            : `It is in the project, but its service ${tool.service} is down.`}{' '}
          Its log says why.
        </p>
        <Link
          to="/logs"
          search={{ env, service: tool.service }}
          className={buttonVariants({ variant: 'outline' })}
        >
          See its log
        </Link>
      </SideSection>
    )
  if (!to)
    return (
      <SideSection title="It is running">
        <p className="m-0 text-text-2">
          It works in the background, and has no page of its own.
        </p>
      </SideSection>
    )
  return (
    <SideSection title="It is running">
      <a
        href={to}
        {...(tool.page ? {} : { target: '_blank', rel: 'noreferrer' })}
        className={buttonVariants()}
      >
        Open {tool.title}
        {tool.page ? null : <ExternalLinkIcon aria-hidden />}
      </a>
      {tool.page ? null : (
        <p className="m-0 [overflow-wrap:anywhere] text-text-2">{address}</p>
      )}
    </SideSection>
  )
}
