/** Changes where phlo finds the values in workbooks with one layout. */
import {
  ActionButton,
  EmptyState,
  Notice,
  PageBody,
  PageHeader,
  PageSkeleton,
  Quiet,
  buttonVariants,
  errorWords,
  leadsTo,
} from '@phlo/observatory'
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getWorkbookLayout, saveWorkbookLayout, workbookFile } from './api'
import { useOnce } from './use-once'
import { layouts, sorted, word } from './words'
import { LayoutDraft } from './layout-draft'
import { NoLayout } from './none'
import { useWorkbooks } from './use-workbooks'
import type { PageProps } from './words'
import type { WorkbookLayout } from './api'

/** What someone is marking is not read again under their hands, so this reads the layout once. */
export function Edit({
  env,
  name,
  search,
}: Omit<PageProps, 'path'> & { name: string }) {
  const { value, error } = useOnce(() => getWorkbookLayout({ env, name }))
  if (!value && !error) return <PageSkeleton />
  return value?.state === 'ok' ? (
    <EditLayout env={env} layout={value.data} file={word(search.file)} />
  ) : (
    <NoLayout env={env} answer={value ?? undefined} error={error} />
  )
}

/** Gets the workbook from its folder, which the browser then hands to the editor. */
function useStored(env: string, name: string, filename: string | undefined) {
  const [stored, setStored] = React.useState<File | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  React.useEffect(() => {
    if (filename === undefined) return
    const leaving = new AbortController()
    const get = async () => {
      const answer = await fetch(workbookFile({ env, name, file: filename }), {
        signal: leaving.signal,
      })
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

function EditLayout({
  env,
  layout,
  file,
}: {
  env: string
  layout: WorkbookLayout
  /** The workbook to show it on. */
  file: string | undefined
}) {
  const { name } = layout
  const { wrong, leftOut, fit } = sorted(layout.files)
  const files = [...wrong, ...leftOut, ...fit]
  const shown = files.find((item) => item.name === file) ?? files[0]
  const { stored, error: unread } = useStored(env, name, shown?.name)
  const saved = React.useRef(false)
  const { doing, error, load } = useWorkbooks(env)
  const others = files.length - 1
  const header = {
    crumbs: [layouts, { label: name, to: `/workbooks/${name}` }],
    title: 'Change the layout',
    meta: shown ? `On ${shown.name}` : undefined,
  }
  const cancel = (
    <Link
      {...leadsTo(`/workbooks/${name}`, { env, file })}
      className={buttonVariants({ variant: 'outline' })}
    >
      Cancel
    </Link>
  )
  const save = (text: string) =>
    void load(
      name,
      () => saveWorkbookLayout({ env, name, text }),
      () => {
        saved.current = true
      },
    )
  if (stored && shown)
    return (
      <LayoutDraft
        env={env}
        name={name}
        workbook={stored}
        start={layout.text}
        saved={saved}
        header={header}
        actions={({ text, changed, fits }) => (
          <>
            {cancel}
            <ActionButton
              operation="v1_workbook_layout_save"
              disabled={doing !== null || !changed || !fits}
              onClick={() => {
                if (text !== null) save(text)
              }}
            >
              {doing ? 'Saving it…' : 'Save and load again'}
            </ActionButton>
          </>
        )}
        above={
          <div className="flex flex-col gap-1.5">
            <Quiet>
              {others > 0
                ? `After you save, phlo reads the other ${others === 1 ? 'workbook' : `${others} workbooks`} this way too, and says so if ${others === 1 ? 'it no longer fits' : 'any of them no longer fit'}.`
                : 'After you save, phlo reads new workbooks this way too.'}
            </Quiet>
            <Notice tone="bad">{error}</Notice>
          </div>
        }
      />
    )
  return (
    <>
      <PageHeader {...header} actions={cancel} />
      {unread ? (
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
