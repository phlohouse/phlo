/** Shows the web page of another tool inside Observatory, where the tool allows that. */
import * as React from 'react'
import { Link, createFileRoute, getRouteApi } from '@tanstack/react-router'
import { FirstStep, OpenWebPage } from '@/components/host/open-tool'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState } from '@/components/phlo/states'
import { usePane, usePanes } from '@/lib/panes/context'
import { shutWords, useWebPages } from '@/lib/web-pages'
import type { Env } from '@/lib/data/types'
import type { WebPage } from '@/lib/web-pages'

export const Route = createFileRoute('/_app/open/$service')({
  loader: async ({ params, parentMatchPromise }) => {
    const { loaderData } = await parentMatchPromise
    return loaderData?.services?.find(({ id }) => id === params.service)?.page
      ?.title
  },
  head: ({ params, loaderData }) => ({
    meta: [{ title: `${loaderData ?? params.service} · phlo` }],
  }),
  component: OpenedTool,
})

function OpenedTool() {
  const { service } = Route.useParams()
  const { env } = Route.useSearch()
  const { services } = getRouteApi('/_app').useLoaderData()
  const tool = useWebPages(services).find((one) => one.service === service)
  const title = tool?.title ?? service
  const open = tool && !tool.shut ? tool.address : null
  return (
    <>
      <PageHeader
        title={title}
        actions={open ? <OpenWebPage service={service} quiet /> : null}
      />
      <FirstStep service={service} env={env} />
      {tool?.inside && open ? (
        <ToolFrame title={title} address={open} />
      ) : (
        <PageBody>
          <EmptyState title={reason(tool, service)}>
            <Next env={env} service={service} tool={tool} />
          </EmptyState>
        </PageBody>
      )}
    </>
  )
}

/** Where someone goes on from a tool that does not show here. */
function Next({
  env,
  service,
  tool,
}: {
  env: Env
  service: string
  tool: WebPage | undefined
}) {
  if (!tool)
    return (
      <Link to="/tools" search={{ env }} className="underline">
        See the tools you can add
      </Link>
    )
  return tool.shut && tool.shut !== 'elsewhere' ? (
    <Link to="/services" search={{ env, pick: service }} className="underline">
      See it under Services
    </Link>
  ) : null
}

const reason = (tool: WebPage | undefined, service: string) =>
  tool
    ? (shutWords(tool) ?? `${tool.title} only opens in a tab of its own`)
    : `Nothing called ${service} has a page here`

/** A click inside it is not a click here, so this has to say which page someone works in. */
function ToolFrame({ title, address }: { title: string; address: string }) {
  const frame = React.useRef<HTMLIFrameElement>(null)
  const pane = usePane()
  const change = usePanes()?.change
  const id = pane?.id
  React.useEffect(() => {
    const onBlur = () => {
      if (id !== undefined && document.activeElement === frame.current)
        change?.((now) => (now.focused === id ? now : { ...now, focused: id }))
    }
    window.addEventListener('blur', onBlur)
    return () => window.removeEventListener('blur', onBlur)
  }, [id, change])
  return (
    <iframe
      ref={frame}
      src={address}
      title={title}
      // It cannot take the whole tab away from Observatory.
      sandbox="allow-scripts allow-same-origin allow-forms allow-popups allow-popups-to-escape-sandbox allow-downloads allow-modals"
      allow="clipboard-write; fullscreen"
      className="min-h-0 w-full flex-1 border-0 bg-white"
    />
  )
}
