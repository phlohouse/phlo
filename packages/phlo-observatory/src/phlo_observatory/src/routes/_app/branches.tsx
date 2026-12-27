/** The branches of a lakehouse: what each one changes, its checks, and the way into the live tables. */
import * as React from 'react'
import { Link, createFileRoute, useRouter } from '@tanstack/react-router'
import {
  GitBranchIcon,
  GitMergeIcon,
  PlusIcon,
  RefreshCwIcon,
  Trash2Icon,
} from 'lucide-react'
import { z } from 'zod'
import {
  createBranch,
  deleteBranch,
  getBranchDetail,
  getBranchesPage,
  rebaseBranch,
  runBranchChecks,
  signAndMerge,
  trialMerge,
} from '@/lib/data/api/branches'
import { PageHeader } from '@/components/phlo/page'
import { EmptyState } from '@/components/phlo/states'
import { Mono } from '@/components/phlo/status'
import { MergeDialog } from '@/components/branches/merge-dialog'
import { NewBranchDialog } from '@/components/branches/new-branch-dialog'
import { BranchGraph } from '@/components/branches/branch-graph'
import { WapRuns } from '@/components/branches/wap-runs'
import { BranchTableChanges } from '@/components/branches/table-changes'
import { BranchReadiness } from '@/components/branches/readiness'
import { buttonVariants } from '@/components/ui/button'
import { ActionButton } from '@/components/phlo/action-button'
import { FactStrip } from '@/components/ui/facts'
import { Segmented } from '@/components/ui/toggle-group'
import {
  Block,
  BlockPair,
  Line,
  Lines,
  ListPad,
  ListStrip,
  PickHeader,
  PickLine,
  PickLines,
  Split,
} from '@/components/ui/split'
import { number } from '@/lib/words'
import { Said } from '@/components/ui/notice'
import { DataTable } from '@/components/ui/table'
import { dayAndClock, useTimeZone } from '@/lib/time'
import type { Column } from '@/components/ui/table'
import type { BranchAction, BranchCheck } from '@/lib/data/api/branches'
import type { Env } from '@/lib/data/types'

const searchSchema = z.object({
  dialog: z.enum(['new-branch', 'merge']).optional(),
  branch: z.string().optional(),
  after: z.string().min(1).optional(),
  view: z.enum(['references', 'wap']).default('references'),
})
export const Route = createFileRoute('/_app/branches')({
  validateSearch: searchSchema,
  loaderDeps: ({ search }) => ({ env: search.env, view: search.view }),
  loader: ({ deps }): Promise<BranchPage> =>
    deps.view === 'wap'
      ? Promise.resolve({ env: deps.env, branches: [], tags: [] })
      : getBranchesPage({ data: { env: deps.env } }),
  head: () => ({ meta: [{ title: 'Branches · phlo' }] }),
  component: BranchesPage,
})

function operationKey(env: string, action: string, intent: string) {
  const storageKey = `phlo:branch:${env}:${action}:${intent}`
  const existing = sessionStorage.getItem(storageKey)
  if (existing) return existing
  const key = crypto.randomUUID()
  sessionStorage.setItem(storageKey, key)
  return key
}

type BranchPage = Awaited<ReturnType<typeof getBranchesPage>>
type Branch = BranchPage['branches'][number]
type BranchDetail = Awaited<ReturnType<typeof getBranchDetail>>

type BranchCommit = Awaited<
  ReturnType<typeof getBranchDetail>
>['commits']['items'][number]

/** Runs name their copies with 32 letters and digits. The first eight tell them apart. */
const shortRuns = (message: string) =>
  message.replace(/(pipeline-run-(?:[a-z]+-)?[0-9a-f]{8})[0-9a-f]{24}/g, '$1')

function whoOf({ author, committer }: BranchCommit) {
  const who = author || committer
  return who?.startsWith('schedule:') ? 'A schedule' : who
}

const commitColumns = (
  zone: string,
  named: boolean,
): ReadonlyArray<Column<BranchCommit>> => [
  {
    key: 'message',
    head: 'Change',
    heads: true,
    cell: (commit) =>
      commit.message ? shortRuns(commit.message) : 'Nobody said what changed',
    title: (commit) => commit.message ?? undefined,
  },
  ...(named
    ? [
        {
          key: 'who',
          head: 'Who',
          width: '140px',
          cell: (commit: BranchCommit) => whoOf(commit) || 'Not known',
        },
      ]
    : []),
  {
    key: 'when',
    head: 'When',
    width: '112px',
    cell: (commit) =>
      commit.committed_at
        ? dayAndClock(commit.committed_at, zone)
        : 'Not known',
  },
  {
    key: 'hash',
    head: 'Commit',
    kind: 'code',
    width: '116px',
    cell: (commit) => commit.hash.slice(0, 12),
    title: (commit) =>
      `${commit.hash}, after ${commit.parent_hashes.join(', ') || 'nothing'}`,
  },
]

function BranchList({
  data,
  picked,
  onPick,
}: {
  data: BranchPage
  picked?: string
  onPick: (name: string) => void
}) {
  if (!data.branches.length)
    return (
      <EmptyState title="These tables have no branches" className="m-3">
        A branch is a copy of all tables to work in. Here each table has one
        live copy. You can still try a new version of a model on a copy of its
        own, on{' '}
        <Link to="/models" className="underline">
          Models
        </Link>
        .
      </EmptyState>
    )
  return (
    <>
      {data.branches.some((branch) => branch.protected) ? null : (
        <Said tone="warn" className="border-b border-line px-3 py-1.5">
          phlo could not find the branch that holds the live tables of{' '}
          {data.env}.
        </Said>
      )}
      <PickLines label="Branches">
        {data.branches.map((branch) => (
          <PickLine
            key={branch.name}
            mark={
              <GitBranchIcon
                aria-hidden
                className="size-3.5 text-muted-foreground"
              />
            }
            title={branch.name}
            when={
              <Mono className="text-[12px]" title={branch.hash}>
                {branch.hash.slice(0, 8)}
              </Mono>
            }
            picked={branch.name === picked}
            onPick={() => onPick(branch.name)}
          >
            {branch.protected ? 'The live tables' : 'A copy to work in'}
          </PickLine>
        ))}
      </PickLines>
      {data.tags.length ? (
        <>
          <ListStrip title="Tags">{number(data.tags.length)}</ListStrip>
          <Lines label="Tags" lined>
            {data.tags.map((tag) => (
              <Line
                key={tag.name}
                aside={
                  <Mono className="text-[12px]" title={tag.hash}>
                    {tag.hash.slice(0, 8)}
                  </Mono>
                }
              >
                <Mono className="text-[12.5px]">{tag.name}</Mono>
              </Line>
            ))}
          </Lines>
        </>
      ) : null}
      <Said className="px-3 py-2">
        Names start with {data.env}. The copies that runs make for themselves
        are under Checked first.
      </Said>
    </>
  )
}

const known = (count: number | null) =>
  count === null ? 'Not known' : number(count)

const allMerged = ({ comparison }: BranchDetail) =>
  comparison.merged && comparison.ahead === 0

function BranchEvidence({
  detail,
  target,
  selected,
  env,
  after,
  checks,
  busy,
  onChecks,
}: {
  checks?: Array<BranchCheck>
  busy: boolean
  onChecks: () => void
  detail: BranchDetail
  target: Branch
  selected: Branch
  env: Env
  after?: string
}) {
  const zone = useTimeZone()
  const { comparison, commits } = detail
  const base = commits.items.findIndex(
    (commit) => commit.hash === comparison.merge_base,
  )
  return (
    <>
      {selected.protected ? null : (
        <FactStrip
          items={[
            ['New here', known(comparison.ahead)],
            [`New on ${target.name}`, known(comparison.behind)],
            [
              comparison.merged ? 'Last merged at' : 'Split off at',
              <Mono key="base">
                {comparison.merge_base?.slice(0, 8) ?? 'Not known'}
              </Mono>,
            ],
            ['Is now at', <Mono key="head">{selected.hash.slice(0, 8)}</Mono>],
          ]}
        />
      )}
      {base >= 0 &&
      !allMerged(detail) &&
      comparison.merge_base !== null &&
      comparison.behind !== null &&
      !selected.protected ? (
        <Block title={`Next to ${target.name}`}>
          <BranchGraph
            name={selected.name}
            targetName={target.name}
            graph={{
              base: comparison.merge_base,
              commits: commits.items
                .slice(0, base)
                .map((commit) => commit.hash)
                .toReversed(),
              behind: comparison.behind,
              mergeable: false,
            }}
            commits={commits.items.map((commit) => ({
              id: commit.hash,
              message: commit.message ?? 'Nobody said what changed',
              who: commit.author ?? commit.committer ?? 'Not known',
              ago: commit.committed_at ?? 'Not known',
            }))}
          />
        </Block>
      ) : null}
      {selected.protected ? null : (
        <BlockPair>
          <BranchReadiness
            branchName={selected.name}
            checks={checks}
            busy={busy}
            onChecks={onChecks}
          />
          <BranchTableChanges env={env} diff={detail.diff} />
        </BlockPair>
      )}
      <Block title="What changed" flush>
        <DataTable
          label="What changed"
          check="branch-commits"
          frameless
          rows={commits.items}
          rowKey={(commit) => commit.hash}
          columns={commitColumns(zone, commits.items.some(whoOf))}
          empty="Nothing has changed yet."
          stacks
        />
        {after || commits.next_cursor ? (
          <ListPad className="flex gap-1.5">
            {after ? (
              <Link
                to="/branches"
                search={{ env, branch: selected.name }}
                className={buttonVariants({ variant: 'outline', size: 'sm' })}
              >
                Back to the newest
              </Link>
            ) : null}
            {commits.next_cursor ? (
              <Link
                to="/branches"
                search={{
                  env,
                  branch: selected.name,
                  after: commits.next_cursor,
                }}
                data-check="older-commits"
                className={buttonVariants({ variant: 'outline', size: 'sm' })}
              >
                Older
              </Link>
            ) : null}
          </ListPad>
        ) : null}
      </Block>
    </>
  )
}

function BranchPane({
  detail,
  after,
  checks,
  onChecks,
  onBack,
  error,
  ...actions
}: React.ComponentProps<typeof BranchActions> & {
  detail?: BranchDetail
  after?: string
  checks?: Array<BranchCheck>
  onChecks: () => void
  onBack: () => void
  error?: string
}) {
  const { selected, target, env, busy } = actions
  return (
    <>
      <PickHeader
        title={selected.name}
        code
        onBack={onBack}
        actions={<BranchActions {...actions} />}
      >
        {selected.protected
          ? 'These are the live tables. A branch changes them when someone merges it.'
          : detail && allMerged(detail)
            ? `${target.name} has everything that is on this branch.`
            : `A copy of the tables. ${target.name} stays as it is until someone merges this.`}
      </PickHeader>
      {error ? (
        <Said tone="bad" className="border-b border-line px-3 py-1.5">
          {error}
        </Said>
      ) : null}
      {detail ? (
        <BranchEvidence
          detail={detail}
          target={target}
          selected={selected}
          env={env}
          after={after}
          checks={checks}
          busy={busy}
          onChecks={onChecks}
        />
      ) : error ? null : (
        <ListPad>
          <Said>Reading the branch…</Said>
        </ListPad>
      )}
    </>
  )
}

function BranchActions({
  selected,
  target,
  busy,
  env,
  run,
  refresh,
}: {
  selected: Branch
  target: Branch
  busy: boolean
  env: Env
  run: (
    work: () => Promise<BranchAction | void>,
    done?: () => void,
  ) => Promise<void>
  refresh: () => Promise<void>
}) {
  if (selected.protected) return null
  return (
    <>
      <ActionButton
        operation="v1_branch_rebase"
        actionContext={{ branch_name: selected.name }}
        variant="outline"
        disabled={busy}
        onClick={() =>
          window.confirm(
            `Rebase ${selected.name}? It gets what is new on ${target.name}, and its own changes go on top.`,
          ) &&
          run(
            () =>
              rebaseBranch({
                data: {
                  env,
                  branch: selected.name,
                  target: target.name,
                  sourceHash: selected.hash,
                  targetHash: target.hash,
                  confirmed: true,
                  idempotencyKey: operationKey(
                    env,
                    'rebase',
                    `${selected.name}@${selected.hash}<-${target.name}@${target.hash}`,
                  ),
                },
              }),
            refresh,
          )
        }
      >
        <RefreshCwIcon /> Rebase
      </ActionButton>
      <ActionButton
        operation="v1_branch_merge"
        actionContext={{ branch_name: selected.name }}
        render={
          <Link
            to="/branches"
            search={{ env, branch: selected.name, dialog: 'merge' }}
          />
        }
      >
        <GitMergeIcon /> Merge
      </ActionButton>
      <ActionButton
        operation="v1_branch_delete"
        actionContext={{ branch_name: selected.name }}
        variant="destructive"
        disabled={busy}
        onClick={() =>
          window.confirm(
            `Delete ${selected.name}? What is only on this branch is lost.`,
          ) &&
          run(
            () =>
              deleteBranch({
                data: {
                  env,
                  branch: selected.name,
                  expectedHash: selected.hash,
                  confirmed: true,
                  idempotencyKey: operationKey(
                    env,
                    'delete',
                    `${selected.name}@${selected.hash}`,
                  ),
                },
              }),
            refresh,
          )
        }
      >
        <Trash2Icon /> Delete
      </ActionButton>
    </>
  )
}

function BranchHeader({
  data,
  view,
  onView,
}: {
  data: BranchPage
  view: 'references' | 'wap'
  onView: (view: 'references' | 'wap') => void
}) {
  const { promotionSource } = Route.useRouteContext()
  return (
    <PageHeader
      title="Branches"
      views={
        <Segmented
          aria-label="Which copies"
          value={view}
          onValueChange={onView}
          options={[
            { value: 'references', label: 'Branches' },
            { value: 'wap', label: 'Checked first' },
          ]}
        />
      }
      actions={
        <>
          {promotionSource ? (
            <Link
              to="/staging"
              search={{ env: promotionSource }}
              className={buttonVariants({ variant: 'outline' })}
            >
              Bring in {promotionSource}
            </Link>
          ) : null}
          {view === 'wap' || !data.branches.length ? null : (
            <ActionButton
              operation="v1_branch_create"
              render={
                <Link
                  to="/branches"
                  search={{ env: data.env, dialog: 'new-branch' }}
                />
              }
            >
              <PlusIcon /> New branch
            </ActionButton>
          )}
        </>
      }
    />
  )
}

function BranchesPage() {
  const data = Route.useLoaderData(),
    { env, dialog, view, branch: selectedName, after } = Route.useSearch(),
    navigate = Route.useNavigate(),
    router = useRouter()
  const target = data.branches.find((branch) => branch.protected)
  const selected =
    data.branches.find((branch) => branch.name === selectedName) ??
    target ??
    data.branches[0]
  const [detail, setDetail] =
    React.useState<Awaited<ReturnType<typeof getBranchDetail>>>()
  const [busy, setBusy] = React.useState(false),
    [error, setError] = React.useState<string>(),
    [checks, setChecks] = React.useState<Array<BranchCheck>>(),
    [trial, setTrial] = React.useState<BranchAction>()
  React.useEffect(() => {
    let current = true
    setDetail(undefined)
    setChecks(undefined)
    setTrial(undefined)
    setError(undefined)
    if (selected && target)
      getBranchDetail({
        data: { env, branch: selected.name, target: target.name, after },
      })
        .then((value) => {
          if (current) setDetail(value)
        })
        .catch((caught) => {
          if (current)
            setError(
              caught instanceof Error
                ? caught.message
                : 'phlo could not read the branch.',
            )
        })
    return () => {
      current = false
    }
  }, [env, selected?.name, selected?.hash, target?.name, target?.hash, after])
  const close = () =>
    navigate({
      search: (current) => ({ ...current, dialog: undefined }),
      replace: true,
    })
  const run = async (
    work: () => Promise<BranchAction | void>,
    done?: () => void | Promise<void>,
  ) => {
    if (busy) return
    setBusy(true)
    setError(undefined)
    try {
      const result = await work()
      if (result && result.status !== 'succeeded')
        throw new Error(
          `The branch did not change: ${result.status}. Load the page again before you retry.`,
        )
      await done?.()
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : 'That did not work.')
    } finally {
      setBusy(false)
    }
  }
  const refresh = async () => {
    close()
    await router.invalidate()
  }
  const checkBranch = async () => {
    if (!selected) return
    setChecks(undefined)
    setTrial(undefined)
    const intent = `${selected.name}@${selected.hash}`
    const result = await runBranchChecks({
      data: {
        env,
        branch: selected.name,
        expectedHash: selected.hash,
        confirmed: true,
        idempotencyKey: operationKey(env, 'checks', intent),
      },
    })
    sessionStorage.removeItem(`phlo:branch:${env}:checks:${intent}`)
    setChecks(result.items)
  }

  return (
    <>
      <BranchHeader
        data={data}
        view={view}
        onView={(next) =>
          void navigate({ search: { env, view: next }, replace: true })
        }
      />
      {view === 'wap' ? (
        <WapRuns key={env} env={env} />
      ) : (
        <Split
          name="branches"
          picked={selectedName !== undefined}
          list={
            <BranchList
              data={data}
              picked={selected?.name}
              onPick={(name) =>
                void navigate({
                  search: { env, branch: name },
                  replace: selectedName !== undefined,
                })
              }
            />
          }
          detail={
            selected && target ? (
              <BranchPane
                selected={selected}
                target={target}
                env={env}
                busy={busy}
                error={dialog === 'merge' ? undefined : error}
                detail={detail}
                after={after}
                checks={checks}
                run={run}
                refresh={refresh}
                onBack={() => void navigate({ search: { env }, replace: true })}
                onChecks={() => void run(checkBranch)}
              />
            ) : undefined
          }
        />
      )}
      <NewBranchDialog
        open={dialog === 'new-branch'}
        env={env}
        refs={[...data.branches, ...data.tags]}
        busy={busy}
        error={error}
        onClose={close}
        onCreate={(name, fromRef) =>
          run(
            () =>
              createBranch({
                data: {
                  env,
                  name,
                  fromRef,
                  confirmed: true,
                  idempotencyKey: operationKey(
                    env,
                    'create',
                    `${name}<-${fromRef}`,
                  ),
                },
              }),
            async () => {
              await navigate({ search: { env, branch: name }, replace: true })
              await router.invalidate()
            },
          )
        }
      />
      {selected && target && !selected.protected ? (
        <MergeDialog
          key={`${env}:${selected.name}:${selected.hash}:${target.name}:${target.hash}`}
          open={dialog === 'merge'}
          branch={selected}
          target={target}
          busy={busy}
          error={error}
          checks={checks}
          trial={trial}
          onClose={close}
          onMessageChange={() => setTrial(undefined)}
          onChecks={() => run(checkBranch)}
          onTrial={(message) =>
            run(async () =>
              setTrial(
                await trialMerge({
                  data: {
                    env,
                    branch: selected.name,
                    target: target.name,
                    sourceHash: selected.hash,
                    targetHash: target.hash,
                    message,
                    confirmed: true,
                    idempotencyKey: operationKey(
                      env,
                      'trial',
                      `${selected.name}@${selected.hash}->${target.name}@${target.hash}:${message}`,
                    ),
                  },
                }),
              ),
            )
          }
          onMerge={(message, signatureTargetVersion) =>
            run(
              () =>
                signAndMerge({
                  data: {
                    env,
                    branch: selected.name,
                    target: target.name,
                    sourceHash: selected.hash,
                    targetHash: target.hash,
                    message,
                    signatureTargetVersion,
                    confirmed: true,
                    idempotencyKey: operationKey(
                      env,
                      'flow',
                      signatureTargetVersion,
                    ),
                    signatureKey: operationKey(
                      env,
                      'signature',
                      `${signatureTargetVersion}:${message}`,
                    ),
                    mergeKey: operationKey(
                      env,
                      'merge',
                      `${signatureTargetVersion}:${message}`,
                    ),
                  },
                }),
              refresh,
            )
          }
        />
      ) : null}
    </>
  )
}
