/** The pages that installed packages bring, and the answer for an address that no page has. */
import { createFileRoute, notFound } from '@tanstack/react-router'
import { getInstalledExtensions } from '@/lib/data/api/extensions'
import { addedPage, below } from '@/lib/added-pages'
import { useExtensionComponent } from '@/components/phlo/extension-slots'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { Said } from '@/components/ui/notice'

export const Route = createFileRoute('/_app/$')({
  loader: async ({ params }) => {
    const path = `/${params._splat ?? ''}`
    const { items } = await getInstalledExtensions()
    const found = addedPage(items, path)
    if (!found) throw notFound()
    // Below its own address, a page is about the thing whose name comes next.
    const [, about] = below(found.route.path, path).split('/')
    return { ...found, about }
  },
  head: ({ loaderData }) => ({
    meta: [
      {
        title: `${loaderData?.about || loaderData?.title || 'No page here'} · phlo`,
      },
    ],
  }),
  component: AddedPage,
})

function AddedPage() {
  const { extension, title, route } = Route.useLoaderData()
  const { env, ...search } = Route.useSearch()
  const { _splat } = Route.useParams()
  const { module, export: exportName } = route
  const { Component: Page, error } = useExtensionComponent(
    extension,
    module,
    exportName,
  )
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
