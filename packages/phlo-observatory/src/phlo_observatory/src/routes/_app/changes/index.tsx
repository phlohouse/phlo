/** Every change to a model: those someone still works on, and those that are finished. */
import { Link, createFileRoute } from '@tanstack/react-router'
import { z } from 'zod'
import { getChanges } from '@/lib/data/api/changes'
import { isOpen } from '@/lib/models'
import { useRefresh } from '@/lib/use-refresh'
import { counted, number } from '@/lib/words'
import { ChangeTable } from '@/components/changes/change-table'
import { PageHeader } from '@/components/phlo/page'
import { PageSkeleton } from '@/components/phlo/states'
import { buttonVariants } from '@/components/ui/button'
import { Said } from '@/components/ui/notice'
import { Pane } from '@/components/ui/split'
import { Segmented } from '@/components/ui/toggle-group'
import { IfPage } from '@/components/phlo/if-page'
import { requirePage } from '@/lib/capability-pages'

export const Route = createFileRoute('/_app/changes/')({
  validateSearch: z.object({
    show: z.enum(['open', 'finished']).default('open').catch('open'),
  }),
  loaderDeps: ({ search }) => ({ env: search.env }),
  loader: ({ deps, context }) => {
    requirePage('changes', context)
    return getChanges({ data: deps })
  },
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
        meta={
          waiting
            ? `${counted(waiting, 'change')} ${waiting === 1 ? 'waits' : 'wait'} for a review`
            : undefined
        }
        views={
          <Segmented
            aria-label="Which changes"
            value={show}
            onValueChange={(next) =>
              void navigate({
                search: (previous) => ({ ...previous, show: next }),
                replace: true,
              })
            }
            options={[
              { value: 'open', label: `Not live yet ${number(open.length)}` },
              {
                value: 'finished',
                label: `Finished ${number(finished.length)}`,
              },
            ]}
          />
        }
        actions={
          <IfPage name="models">
            <Link
              to="/models"
              search={{ env }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Change a model
            </Link>
          </IfPage>
        }
      />
      <Pane>
        <ChangeTable
          env={env}
          changes={show === 'open' ? open : finished}
          empty={
            show === 'open'
              ? 'Nobody is changing a model now.'
              : 'No change has gone live yet.'
          }
        />
        <Said className="px-3 py-2">
          A change is new SQL for one model or several. It is tried on a private
          copy first, and{' '}
          {required ? 'someone else approves it' : 'someone can review it'}{' '}
          before it goes live.
        </Said>
      </Pane>
    </>
  )
}
