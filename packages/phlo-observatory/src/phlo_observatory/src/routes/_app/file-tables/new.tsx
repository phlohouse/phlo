/** A file becomes a table: choose one, answer what phlo can't know, and load it. */
import { createFileRoute, redirect } from '@tanstack/react-router'
import { z } from 'zod'
import { getCsvUploadForNavigation } from '@/lib/data/api/uploads'
import { requireKind } from '@/lib/source-kinds'
import { StepOf } from '@/components/file-tables/path'
import { ReadFile } from '@/components/file-tables/read-file'
import { Start } from '@/components/file-tables/start'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'

export const Route = createFileRoute('/_app/file-tables/new')({
  validateSearch: z.object({
    upload: z
      .string()
      .regex(/^[a-f0-9]{32}$/)
      .optional()
      .catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env, upload: search.upload }),
  loader: async ({ deps: { env, upload } }) => {
    await requireKind('csv-table')
    if (!upload) return { env, upload: null }
    const kept = await getCsvUploadForNavigation({
      data: { env, upload_id: upload },
    })
    // The file has been cleared away since.
    if (!kept) throw redirect({ to: '/file-tables/new', search: { env } })
    return { env, upload: kept }
  },
  head: () => ({ meta: [{ title: 'A table from a file · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: NewFileTable,
})

function NewFileTable() {
  const { env, upload } = Route.useLoaderData()
  if (!upload)
    return (
      <>
        <PageHeader
          crumbs={[{ label: 'Sources', to: '/sources' }]}
          title="Upload a file"
        />
        <PageBody>
          <Start env={env} sources={false} />
        </PageBody>
      </>
    )
  return (
    <>
      <PageHeader
        crumbs={[{ label: 'Home', to: '/' }]}
        title={<span className="font-mono text-[13px]">{upload.filename}</span>}
        actions={<StepOf step={1} />}
      />
      <ReadFile key={upload.upload_id} env={env} upload={upload} />
    </>
  )
}
