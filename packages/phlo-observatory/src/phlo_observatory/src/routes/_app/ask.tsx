/** Flo as a whole page. The chat itself is in the shell, so that it goes on beside other pages. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { useAssistant } from '@/components/ask/assistant'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Notice } from '@/components/ui/notice'

export const Route = createFileRoute('/_app/ask')({
  validateSearch: z.object({
    chat: z.string().max(128).optional().catch(undefined),
  }),
  head: () => ({ meta: [{ title: 'Flo · phlo' }] }),
  component: AskPage,
})

/** What is here while there is no chat to show. */
function AskPage() {
  const { state, error, allowed, full } = useAssistant()
  const { env } = Route.useSearch()
  if (full || (allowed && !state && !error)) return <PageSkeleton />
  return (
    <>
      <PageHeader title="Flo" />
      <PageBody>
        {!allowed ? (
          <EmptyState title="Your role may not use Flo">
            Someone who gives people their roles can change that, in People and
            access.
          </EmptyState>
        ) : error ? (
          <Notice tone="bad">{error}</Notice>
        ) : (
          <EmptyState
            title="Flo is off"
            action={
              <Link
                to="/settings"
                search={{ env, show: 'assistant', setup: 'use' }}
                className="text-link hover:underline"
              >
                Set it up in Settings
              </Link>
            }
          >
            It needs a language model, which an administrator chooses.
          </EmptyState>
        )}
      </PageBody>
    </>
  )
}
