/** Every change to a model: those someone still works on, and those that are finished. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getChanges } from '@/lib/data/api/changes'
import { isOpen } from '@/lib/models'
import { useRefresh } from '@/lib/use-refresh'
import { counted } from '@/lib/words'
import { PageTitle } from '@/components/activity/panel'
import { ChangeTable } from '@/components/changes/change-table'
import { PageBody, PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { buttonVariants } from '@/components/ui/button'
import { Segmented } from '@/components/ui/toggle-group'

export const Route = createFileRoute('/_app/changes/')({
  validateSearch: z.object({
    show: z.enum(['open', 'finished']).default('open').catch('open'),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps }) => getChanges({ data: deps }),
  head: () => ({ meta: [{ title: 'Changes · phlo' }] }),
  pendingComponent: PageSkeleton,
  component: ChangesPage,
})

function ChangesPage() {
  const { items, review_required: required } = Route.useLoaderData()
  const { env, show } = Route.useSearch()
  const navigate = Route.useNavigate()
  useRefresh(30)
  const open = items.filter(isOpen)
  const finished = items.filter((change) => !isOpen(change))
  const waiting = open.filter((change) => change.state === 'review').length
  return (
    <>
      <PageHeader
        title="Changes"
        actions={
          <Link
            to="/models"
            search={{ env }}
            className={buttonVariants({ variant: 'outline' })}
          >
            Change a model
          </Link>
        }
      />
      <PageBody>
        <PageTitle
          title={
            waiting
              ? `${counted(waiting, 'change')} ${waiting === 1 ? 'waits' : 'wait'} for a review`
              : open.length
                ? `${counted(open.length, 'change')} not live yet`
                : 'Nothing waits to go live'
          }
        >
          A change is new SQL for a model. It is tried on a private copy first,
          and {required ? 'someone else approves it' : 'someone can review it'}{' '}
          before it goes live.
        </PageTitle>
        <Segmented
          aria-label="Which changes"
          className="self-start"
          value={show}
          onValueChange={(next) =>
            void navigate({
              search: (previous) => ({ ...previous, show: next }),
              replace: true,
            })
          }
          options={[
            { value: 'open', label: `Not live yet (${open.length})` },
            { value: 'finished', label: `Finished (${finished.length})` },
          ]}
        />
        <ChangeTable
          env={env}
          changes={show === 'open' ? open : finished}
          empty={
            show === 'open'
              ? 'Nobody is changing a model now.'
              : 'No change has gone live yet.'
          }
        />
      </PageBody>
    </>
  )
}
