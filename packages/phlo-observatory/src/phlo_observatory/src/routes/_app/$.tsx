/** The pages that installed packages bring, and the answer for an address that no page has. */
import * as React from 'react'
import { createFileRoute, notFound } from '@tanstack/react-router'
import { getInstalledExtensions } from '@/lib/data/api/extensions'
import { addedPage, below } from '@/lib/added-pages'
import { loadExtensionComponent } from '@/components/phlo/extension-slots'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { Said } from '@/components/ui/notice'

export const Route = createFileRoute('/_app/$')({
  loader: async ({ params }) => {
    const path = `/${params._splat ?? ''}`
    const { items } = await getInstalledExtensions()
    const found = addedPage(items, path)
    if (!found) throw notFound()
    return found
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.title ?? 'No page here'} · phlo` }],
  }),
  component: AddedPage,
})

function AddedPage() {
  const { extension, title, route } = Route.useLoaderData()
  const { env, ...search } = Route.useSearch()
  const { _splat } = Route.useParams()
  const { module, export: exportName } = route
  const [page, setPage] = React.useState<React.ComponentType<
    Record<string, unknown>
  > | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  React.useEffect(() => {
    let here = true
    setPage(null)
    setError(null)
    loadExtensionComponent(extension, module, exportName).then(
      (component) => {
        if (here) setPage(() => component)
      },
      (caught: unknown) => {
        if (here)
          setError(
            caught instanceof Error ? caught.message : 'It could not be read.',
          )
      },
    )
    return () => {
      here = false
    }
  }, [extension, module, exportName])

  const Page = page
  const shown = Page ? (
    <Page
      env={env}
      path={below(route.path, `/${_splat ?? ''}`)}
      search={search}
    />
  ) : null
  if (shown && route.whole_page) return shown
  return (
    <>
      <PageHeader title={title} />
      <PageBody>
        {shown ??
          (error ? (
            <Said tone="bad" data-check="unread">
              The page that {extension} brings did not open. {error}
            </Said>
          ) : (
            <Said>Opening {title}…</Said>
          ))}
      </PageBody>
    </>
  )
}
