/** The project's models: find one, read its SQL, and change it. */
import { Link, createFileRoute } from '@tanstack/react-router'
import * as React from 'react'
import { z } from 'zod'
import { getAssetDetail } from '@/lib/data/api/assets'
import { getModelsPage } from '@/lib/data/api/models'
import { isOpen, pickModels } from '@/lib/models'
import { counted, tableName } from '@/lib/words'
import {
  SuggestModels,
  SuggestedActions,
  SuggestedModels,
  useModelIdeas,
} from '@/components/ask/suggested-models'
import { CommandLine } from '@/components/activity/command-line'
import { ChecksTab } from '@/components/assets/checks'
import { ColumnsTab } from '@/components/assets/columns'
import { ChangeTable } from '@/components/changes/change-table'
import { Depends } from '@/components/models/depends'
import { ModelList } from '@/components/models/model-list'
import { ModelActions, SqlTab, useModelText } from '@/components/models/sql-tab'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState, PageSkeleton } from '@/components/phlo/states'
import { Mono } from '@/components/phlo/status'
import { Badge } from '@/components/ui/badge'
import { buttonVariants } from '@/components/ui/button'
import { Notice } from '@/components/ui/notice'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/menu'
import { Block, Pane, PickHeader } from '@/components/ui/split'
import { SideList, SidePanel, SideSection } from '@/components/ui/side'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { IfPage } from '@/components/phlo/if-page'
import { requirePage } from '@/lib/capability-pages'
import type { ModelIdeas } from '@/components/ask/suggested-models'
import type { PickedModel } from '@/lib/data/api/models'
import type { ModelSource } from '@/lib/data/api/transform'
import type { Env } from '@/lib/data/types'

const tabSchema = z.enum(['sql', 'columns', 'checks', 'changes'])
type Tab = z.infer<typeof tabSchema>
const labels: Record<Tab, string> = {
  sql: 'SQL',
  columns: 'Columns',
  checks: 'Checks',
  changes: 'Changes',
}

export const Route = createFileRoute('/_app/models')({
  validateSearch: z.object({
    model: z.string().max(512).optional(),
    tab: tabSchema.default('sql').catch('sql'),
    /** What the model suggested is open, also after a reload or the way back. */
    ideas: z.literal(true).optional().catch(undefined),
  }),
  loaderDeps: ({ search: { env, model, tab } }) => ({ env, model, tab }),
  loader: async ({ deps: { env, model, tab }, context }) => {
    requirePage('models', context)
    const page = await getModelsPage({ data: { env, model } })
    const detail =
      page.picked && (tab === 'columns' || tab === 'checks')
        ? await getAssetDetail({ data: { env, id: page.picked.model, tab } })
        : null
    return { ...page, detail }
  },
  head: ({ match }) => ({
    meta: [{ title: `${match.search.model ?? 'Models'} · phlo` }],
  }),
  pendingComponent: PageSkeleton,
  component: ModelsPage,
})

type Page = ReturnType<typeof Route.useLoaderData>

function ModelsPage() {
  const page = Route.useLoaderData()
  const { env, model, ideas: showsIdeas = false } = Route.useSearch()
  const navigate = Route.useNavigate()
  const { models: listed, tables, changes, picked } = page
  const models = React.useMemo(
    () => pickModels(listed, tables),
    [listed, tables],
  )
  const ideas = useModelIdeas(
    showsIdeas,
    (open) =>
      void navigate({
        search: (previous) => ({ ...previous, ideas: open || undefined }),
      }),
  )
  if (ideas.open && !model)
    return (
      <>
        <PageHeader
          crumbs={[{ label: 'Models', to: '/models' }]}
          title="Suggested models"
          actions={<SuggestedActions ideas={ideas} />}
        />
        <SuggestedModels ideas={ideas} />
      </>
    )
  if (!page.available || !models.length)
    return (
      <>
        <PageHeader title="Models" actions={<SuggestModels ideas={ideas} />} />
        <EmptyState
          className="m-4 @two/page:m-6"
          title="No models yet"
          action={
            <IfPage name="query">
              <Link to="/query" search={{ env }}>
                Write a query
              </Link>
            </IfPage>
          }
        >
          A model is a query that phlo keeps as a table.{' '}
          <IfPage name="query">
            Write one on the Query page and choose “Make it a table”.{' '}
          </IfPage>
          {page.trouble}
        </EmptyState>
      </>
    )
  const list = (
    <ModelList
      env={env}
      models={models}
      changes={changes}
      picked={picked?.model}
    />
  )
  if (!picked)
    return (
      <>
        <PageHeader title="Models" actions={<OnPhone list={list} />} />
        <div className="flex min-h-0 flex-1">
          <SideList name="models" hides aria-label="Models">
            {list}
          </SideList>
          {model ? (
            <EmptyState
              className="m-4 flex-1 self-start @two/page:m-6"
              title="There is no such model"
              action={
                <Link to="/models" search={{ env }}>
                  See all models
                </Link>
              }
            >
              This project has no model called {model}. It may have another name
              now, or be gone.
            </EmptyState>
          ) : (
            <Start env={env} page={page} count={models.length} ideas={ideas} />
          )}
        </div>
      </>
    )
  if (picked.source.state === 'unavailable')
    return (
      <>
        <Header name={picked.model} list={list} />
        <div className="flex min-h-0 flex-1">
          <SideList name="models" hides aria-label="Models">
            {list}
          </SideList>
          <Notice
            tone="bad"
            className="m-4 min-w-0 flex-1 self-start @two/page:m-6"
          >
            {picked.source.error}
          </Notice>
        </div>
      </>
    )
  return (
    <Model
      key={picked.model}
      env={env}
      page={page}
      picked={picked}
      source={picked.source.data}
      list={list}
    />
  )
}

function OnPhone({ list }: { list: React.ReactNode }) {
  return (
    <Popover>
      <PopoverTrigger
        className={buttonVariants({
          variant: 'outline',
          className: '@two/page:hidden',
        })}
      >
        Models
      </PopoverTrigger>
      <PopoverContent className="max-h-[70dvh] w-[320px] overflow-y-auto p-2.5">
        {list}
      </PopoverContent>
    </Popover>
  )
}

function Header({
  name,
  list,
  children,
}: {
  name: string
  list: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <PageHeader
      crumbs={[{ label: 'Models', to: '/models' }]}
      title={
        <Mono className="text-[13px]" title={name}>
          {name}
        </Mono>
      }
      actions={
        <>
          <OnPhone list={list} />
          {children}
        </>
      }
    />
  )
}

/** Before one is picked: what a model is, and what people are changing. */
function Start({
  env,
  page: { changes, engine },
  count,
  ideas,
}: {
  env: Env
  page: Page
  count: number
  ideas: ModelIdeas
}) {
  const open = changes.filter(isOpen)
  return (
    <Pane>
      <PickHeader title={`${counted(count, 'table')} made with SQL`}>
        Each one is a model: a query that {engine} keeps as a table. Pick one to
        read or change its SQL. The live table carries on as it was until you
        put the change live.
      </PickHeader>
      <Block
        title="Being changed"
        aside={open.length ? counted(open.length, 'change') : undefined}
        flush
      >
        <ChangeTable
          env={env}
          changes={open}
          empty="Nobody is changing a model now."
        />
      </Block>
      {ideas.ready ? (
        <Block title="Worth making into a model">
          <p className="m-0 mb-2 text-muted-foreground">
            {ideas.left
              ? 'These wait until you make them or say that they are not useful.'
              : 'Look for questions that people keep asking, and draft a table for each.'}
          </p>
          <SuggestModels ideas={ideas} />
        </Block>
      ) : null}
    </Pane>
  )
}

function Model({
  env,
  page,
  picked,
  source,
  list,
}: {
  env: Env
  page: Page
  picked: PickedModel
  source: ModelSource
  list: React.ReactNode
}) {
  const { tab } = Route.useSearch()
  const navigate = Route.useNavigate()
  const writing = useModelText(env, picked, source)
  return (
    <>
      <Header name={picked.model} list={list}>
        {picked.change ? (
          <Link
            to="/changes/$changeId"
            params={{ changeId: picked.change.id }}
            search={{ env }}
            className={buttonVariants({ variant: 'outline' })}
          >
            Your change
          </Link>
        ) : null}
        {source.fixed_because ? (
          <Badge>Read only</Badge>
        ) : (
          <ModelActions writing={writing} hasChange={picked.change !== null} />
        )}
      </Header>
      <div className="flex min-h-0 flex-1">
        <SideList name="models" hides aria-label="Models">
          {list}
        </SideList>
        <Tabs
          value={tab}
          className="min-w-0 flex-1 overflow-y-auto"
          onValueChange={(value) =>
            void navigate({
              search: (previous) => ({
                ...previous,
                tab: tabSchema.parse(value),
              }),
              replace: true,
            })
          }
        >
          <TabsList aria-label="Parts of this model">
            {tabSchema.options.map((value) => (
              <TabsTrigger key={value} value={value}>
                {labels[value]}
              </TabsTrigger>
            ))}
          </TabsList>
          <TabsContent value={tab} className="flex flex-col">
            {tab === 'sql' ? (
              <div className="flex min-w-0 flex-1 flex-col @5xl/page:flex-row">
                <SqlTab
                  env={env}
                  picked={picked}
                  source={source}
                  writing={writing}
                />
                <About env={env} picked={picked} source={source} />
              </div>
            ) : tab === 'changes' ? (
              <ChangeTable
                env={env}
                changes={picked.changes}
                empty="Nobody has changed it from here yet."
              />
            ) : (
              <Detail env={env} detail={page.detail} />
            )}
          </TabsContent>
        </Tabs>
      </div>
    </>
  )
}

function About({
  env,
  picked,
  source,
}: {
  env: Env
  picked: PickedModel
  source: ModelSource
}) {
  return (
    <SidePanel
      name="model"
      usual={340}
      from="xl"
      aria-label="More about this model"
    >
      <Depends env={env} asset={picked.model} map={picked.map} />
      <SideSection title="Before a change goes live">
        <ol className="m-0 flex list-decimal flex-col gap-2 pl-4 leading-normal text-text-2">
          <li>Try it on a private copy, and see which rows change.</li>
          <li>
            {picked.review_required
              ? 'Someone else approves it.'
              : 'Ask for a review, if you want one.'}
          </li>
          <li>Put it live. You can undo it.</li>
        </ol>
      </SideSection>
      <SideSection title="Its table">
        <Link
          to="/assets/$assetId"
          params={{ assetId: picked.model }}
          search={{ env }}
          className="font-mono text-[12.5px] [overflow-wrap:anywhere]"
        >
          {tableName(picked.model)}
        </Link>
      </SideSection>
      <SideSection title="In your own editor">
        <p className="m-0 leading-normal text-text-2">
          Its file is{' '}
          <span className="font-mono text-[12.5px] [overflow-wrap:anywhere]">
            {source.path}
          </span>
          . Change it there, and try it with:
        </p>
        <CommandLine command={`phlo try run ${picked.model}`} />
      </SideSection>
    </SidePanel>
  )
}

function Detail({ env, detail }: { env: Env; detail: Page['detail'] }) {
  if (detail?.kind === 'columns')
    return (
      <ColumnsTab
        asset={detail.asset}
        history={detail.history}
        hidden={null}
        env={env}
      />
    )
  if (detail?.kind === 'checks')
    return (
      <ChecksTab
        checks={detail.checks}
        env={env}
        addCheck={
          <Link
            to="/assets/$assetId"
            params={{ assetId: detail.asset.id }}
            search={{ env, tab: 'checks', dialog: 'audit' }}
            className={buttonVariants({ variant: 'outline' })}
          >
            Add a check
          </Link>
        }
      />
    )
  return (
    <Notice tone="warn" className="m-4 @two/page:m-6">
      {detail?.kind === 'unavailable'
        ? detail.message
        : 'This could not be read.'}
    </Notice>
  )
}
