/** Changes where phlo finds the values in workbooks with one layout. */
import * as React from 'react'
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getWorkbookLayout, saveWorkbookLayout } from '@/lib/data/api/workbooks'
import { sorted } from '@/lib/workbooks'
import { errorWords } from '@/lib/words'
import { Quiet } from '@/components/file-tables/path'
import { ActionButton } from '@/components/phlo/action-button'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { buttonVariants } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import { LayoutDraft } from '@/components/workbooks/layout-draft'
import { NoWorkbooks } from '@/components/workbooks/none'
import { useWorkbooks } from '@/components/workbooks/use-workbooks'
import type { Env } from '@/lib/data/types'

export const Route = createFileRoute('/_app/workbooks/$name/edit')({
  validateSearch: z.object({
    /** The workbook to show it on. */
    file: z.string().max(255).optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ params: { name }, deps: { env } }) =>
    getWorkbookLayout({ data: { env, name } }),
  // What someone is marking is not read again under their hands.
  staleTime: Infinity,
  gcTime: 0,
  head: ({ params }) => ({
    meta: [{ title: `Change ${params.name} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  notFoundComponent: NoWorkbooks,
  component: EditLayout,
})

/** Gets the workbook from its folder, which the browser then hands to the editor. */
function useStored(env: Env, name: string, filename: string | undefined) {
  const [stored, setStored] = React.useState<File | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  React.useEffect(() => {
    if (filename === undefined) return
    const leaving = new AbortController()
    const get = async () => {
      const answer = await fetch(
        `/io/workbooks/${name}/${encodeURIComponent(filename)}?${new URLSearchParams({ env })}`,
        { signal: leaving.signal },
      )
      if (!answer.ok) throw new Error('The workbook could not be read.')
      setStored(new File([await answer.blob()], filename))
    }
    get().catch((reason: unknown) => {
      if (!leaving.signal.aborted) setError(errorWords(reason))
    })
    return () => leaving.abort()
  }, [env, name, filename])
  return { stored, error }
}

function EditLayout() {
  const layout = Route.useLoaderData()
  const { env, file } = Route.useSearch()
  const { name } = layout
  const { wrong, leftOut, fit } = sorted(layout.files)
  const files = [...wrong, ...leftOut, ...fit]
  const shown = files.find((item) => item.name === file) ?? files[0]
  const { stored, error: unread } = useStored(env, name, shown?.name)
  const saved = React.useRef(false)
  const { doing, error, load } = useWorkbooks(env)
  const others = files.length - 1
  return (
    <>
      <PageHeader
        crumbs={[
          {
            label: 'Excel',
            to: '/sources',
            search: { tab: 'workbooks' },
          },
          { label: name, to: `/workbooks/${name}` },
        ]}
        title="Change the layout"
        meta={shown ? `On ${shown.name}` : undefined}
        actions={
          <Link
            to="/workbooks/$name"
            params={{ name }}
            search={{ env, file }}
            className={buttonVariants({ variant: 'outline' })}
          >
            Cancel
          </Link>
        }
      />
      {stored && shown ? (
        <LayoutDraft
          env={env}
          name={name}
          workbook={stored}
          start={layout.text}
          saved={saved}
          aside={({ text, changed, fits }) => (
            <div className="flex flex-col gap-2">
              <ActionButton
                operation="v1_workbook_layout_save"
                disabled={doing !== null || !changed || !fits}
                onClick={() => {
                  if (text === null) return
                  void load(
                    name,
                    () => saveWorkbookLayout({ data: { env, name, text } }),
                    () => {
                      saved.current = true
                    },
                  )
                }}
              >
                {doing ? 'Saving it…' : 'Save and load again'}
              </ActionButton>
              <Quiet>
                {others > 0
                  ? `phlo then reads the other ${others === 1 ? 'workbook' : `${others} workbooks`} this way too, and says so if ${others === 1 ? 'it no longer fits' : 'any of them no longer fit'}.`
                  : 'phlo then reads new workbooks this way too.'}
              </Quiet>
              <Notice tone="bad">{error}</Notice>
            </div>
          )}
        />
      ) : unread ? (
        <PageBody>
          <Notice tone="bad" data-check="unread">
            {unread}
          </Notice>
        </PageBody>
      ) : shown ? (
        <PageSkeleton />
      ) : (
        <PageBody>
          <EmptyState title="There is no workbook to show it on">
            Add one first, and come back.
          </EmptyState>
        </PageBody>
      )}
    </>
  )
}
