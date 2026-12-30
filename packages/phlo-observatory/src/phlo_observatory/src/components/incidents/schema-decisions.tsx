/** Records schema choices from observed branches and revision-bound field differences. */
import * as React from 'react'
import { BranchesLink } from '@/components/branches/branches-link'
import {
  getBranchSchemaDiff,
  getBranchDetail as loadBranchDetail,
  getBranchesPage as loadBranches,
} from '@/lib/data/api/branches'
import {
  getSchemaDecisions,
  incidentOperationKey,
  recordSchemaDecision,
} from '@/lib/data/api/incidents'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Badge } from '@/components/ui/badge'
import { Block } from '@/components/ui/split'
import { Said } from '@/components/ui/notice'
import { OptionCard, RadioGroup } from '@/components/ui/checkbox'
import { Labelled } from '@/components/ui/field'
import { Fold } from '@/components/ui/fold'
import type {
  BranchSchemaComparison,
  getBranchDetail,
  getBranchesPage,
} from '@/lib/data/api/branches'

type Detail = Awaited<ReturnType<typeof getBranchDetail>>
type Refs = Awaited<ReturnType<typeof getBranchesPage>>
type Choice = 'source' | 'target'

function useSchemaContext(env: string, assetId?: string) {
  const [refs, setRefs] = React.useState<Refs>()
  const [source, setSource] = React.useState('')
  const [target, setTarget] = React.useState('')
  const [table, setTable] = React.useState('')
  const [detail, setDetail] = React.useState<Detail>()
  const [schema, setSchema] = React.useState<BranchSchemaComparison>()
  const [error, setError] = React.useState<string>()
  const [revision, setRevision] = React.useState(0)
  React.useEffect(() => {
    let active = true
    void loadBranches({ data: { env } })
      .then((value) => {
        if (active) {
          setRefs(value)
          setSource(
            value.branches.find((branch) => !branch.protected)?.name ?? '',
          )
          setTarget(
            value.branches.find((branch) => branch.protected)?.name ?? '',
          )
        }
      })
      .catch((caught: unknown) => {
        if (active)
          setError(
            caught instanceof Error ? caught.message : 'Branches unavailable.',
          )
      })
    return () => {
      active = false
    }
  }, [env])
  React.useEffect(() => {
    let active = true
    setDetail(undefined)
    setSchema(undefined)
    setError(undefined)
    setTable('')
    if (source && target && source !== target)
      void loadBranchDetail({ data: { env, branch: source, target } })
        .then((value) => {
          if (active) {
            setDetail(value)
            setTable(
              assetId
                ? (value.diff.items.find(
                    (item) => item.key === assetId.replaceAll('/', '.'),
                  )?.key ?? '')
                : (value.diff.items[0]?.key ?? ''),
            )
          }
        })
        .catch((caught: unknown) => {
          if (active)
            setError(
              caught instanceof Error
                ? caught.message
                : 'Comparison unavailable.',
            )
        })
    return () => {
      active = false
    }
  }, [env, source, target, revision, assetId])
  React.useEffect(() => {
    let active = true
    setSchema(undefined)
    setError(undefined)
    if (detail && table)
      void getBranchSchemaDiff({
        data: {
          env,
          branch: source,
          target,
          tableKey: table,
          sourceHash: detail.diff.source_hash,
          targetHash: detail.diff.target_hash,
        },
      })
        .then((value) => {
          if (active) setSchema(value)
        })
        .catch((caught: unknown) => {
          if (active)
            setError(
              caught instanceof Error
                ? caught.message
                : 'Schema differences unavailable.',
            )
        })
    return () => {
      active = false
    }
  }, [env, source, target, detail, table])
  return {
    refs,
    /** Where tables have no branches there are no two versions to choose from. */
    branchless: refs?.branches.length === 0,
    source,
    target,
    table,
    detail,
    schema,
    error,
    setSource,
    setTarget,
    setTable,
    refresh: () => setRevision((value) => value + 1),
  }
}

function ColumnChoice({
  column,
  choice,
  onChange,
}: {
  column: BranchSchemaComparison['columns'][number]
  choice?: Choice
  onChange: (side: Choice) => void
}) {
  return (
    <fieldset className="overflow-hidden rounded-lg border border-line">
      <legend className="sr-only">
        Choose the definition of {column.name}
      </legend>
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-raised px-2.5 py-1">
        <span className="font-mono text-[13px]">{column.name}</span>
        <Badge variant={choice ? 'ok' : 'warn'}>
          {choice ? 'Chosen' : 'Decision needed'}
        </Badge>
      </div>
      <RadioGroup
        aria-label={`The definition of ${column.name}`}
        className="grid gap-1.5 p-1.5 @min-[40rem]/page:grid-cols-2"
        value={choice ?? ''}
        onValueChange={(side) => onChange(side as Choice)}
      >
        {(['target', 'source'] as const).map((side) => {
          const field = column[side]
          return (
            <OptionCard
              key={side}
              value={side}
              title={`Keep ${side === 'target' ? 'target branch' : 'source branch'}`}
              hint={
                <>
                  <span className="block font-mono [overflow-wrap:anywhere]">
                    {field ? `${field.name} ${field.type}` : 'Column absent'}
                  </span>
                  {field
                    ? `Field ${field.field_id} · ${field.required ? 'required' : 'nullable'}${field.doc ? ` · ${field.doc}` : ''}`
                    : null}
                </>
              }
            />
          )
        })}
      </RadioGroup>
    </fieldset>
  )
}

function SchemaBranchSelection({
  env,
  context,
}: {
  env: string
  context: ReturnType<typeof useSchemaContext>
}) {
  return (
    <>
      <div className="grid gap-2 @min-[40rem]/page:grid-cols-2">
        <Labelled label="Source branch">
          <Select
            aria-label="Source branch"
            value={context.source}
            onValueChange={context.setSource}
            options={(context.refs?.branches ?? [])
              .filter((branch) => !branch.protected)
              .map((branch) => ({ value: branch.name, label: branch.name }))}
          />
        </Labelled>
        <Labelled label="Target branch">
          <Select
            aria-label="Target branch"
            value={context.target}
            onValueChange={context.setTarget}
            options={(context.refs?.branches ?? []).map((branch) => ({
              value: branch.name,
              label: branch.name,
            }))}
          />
        </Labelled>
      </div>
      {!context.source && context.refs ? (
        <p className="m-0 text-[13px]">
          {env} has no branch to compare with.
          <BranchesLink search={{ env, dialog: 'new-branch' }}>
            {' '}
            Make one
          </BranchesLink>
        </p>
      ) : null}
      {context.detail ? (
        <Labelled label="Changed table">
          <Select
            aria-label="Changed table"
            value={context.table}
            onValueChange={context.setTable}
            options={context.detail.diff.items.map((item) => ({
              value: item.key,
              label: `${item.key} · ${item.status}`,
            }))}
          />
        </Labelled>
      ) : null}
      {context.detail && !context.detail.diff.items.length ? (
        <p className="m-0 text-[13px] text-muted-foreground">
          No table differs between these two branches.
        </p>
      ) : null}
    </>
  )
}

function SchemaDecisionWorkspace({
  env,
  incidentId,
  assetId,
}: {
  env: string
  incidentId: string
  assetId?: string
}) {
  const context = useSchemaContext(env, assetId)
  const [choices, setChoices] = React.useState<Record<string, Choice>>({})
  const [note, setNote] = React.useState('')
  const [pending, setPending] = React.useState(false)
  const [error, setError] = React.useState<string>()
  const [decisions, setDecisions] =
    React.useState<Awaited<ReturnType<typeof getSchemaDecisions>>>()
  React.useEffect(() => {
    let active = true
    void getSchemaDecisions({ data: { env, id: incidentId } })
      .then((value) => {
        if (active) setDecisions(value)
      })
      .catch((caught: unknown) => {
        if (active)
          setError(
            caught instanceof Error
              ? caught.message
              : 'Recorded decisions unavailable.',
          )
      })
    return () => {
      active = false
    }
  }, [env, incidentId])
  React.useLayoutEffect(() => {
    setChoices({})
  }, [context.schema])
  const schema = context.schema
  const recorded = schema
    ? decisions?.items.find(
        (decision) =>
          decision.env === env &&
          decision.incident_id === incidentId &&
          decision.source_ref === schema.source &&
          decision.target_ref === schema.target &&
          decision.source_hash === schema.source_hash &&
          decision.target_hash === schema.target_hash &&
          decision.table_key === schema.table_key,
      )
    : undefined
  const complete =
    !recorded &&
    schema &&
    schema.columns.length > 0 &&
    schema.columns.every((column) => choices[column.name])
  async function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!schema || recorded || !complete || !note.trim() || pending) return
    setPending(true)
    setError(undefined)
    const decision = {
      source_ref: schema.source,
      target_ref: schema.target,
      source_hash: schema.source_hash,
      target_hash: schema.target_hash,
      table_key: schema.table_key,
      columns: choices,
      justification: note.trim(),
    }
    try {
      await recordSchemaDecision({
        data: {
          env,
          id: incidentId,
          decision,
          idempotencyKey: incidentOperationKey(
            env,
            incidentId,
            'schema-decision',
            JSON.stringify(decision),
          ),
        },
      })
      setDecisions(await getSchemaDecisions({ data: { env, id: incidentId } }))
    } catch (caught) {
      setError(
        caught instanceof Error
          ? caught.message
          : 'Decision could not be recorded.',
      )
    } finally {
      setPending(false)
    }
  }
  if (context.branchless) return null
  return (
    <Block
      title={recorded ? 'Decision recorded' : 'Decision needed'}
      aside={
        <Button variant="link" onClick={context.refresh} disabled={pending}>
          Read the branches again
        </Button>
      }
    >
      <div className="flex flex-col gap-2.5">
        <Said>
          For each column that differs, choose which of the two branches is
          right. A choice holds for the branches as they are now.
        </Said>
        <SchemaBranchSelection env={env} context={context} />
        {recorded ? (
          <article
            aria-label="Recorded decision for current revisions"
            className="flex flex-col gap-1.5 [&>*]:m-0"
          >
            <Badge variant="ok">Recorded for these revisions</Badge>
            <p className="break-all font-mono">{recorded.table_key}</p>
            <ul className="space-y-1">
              {Object.entries(recorded.columns).map(([name, side]) => (
                <li key={name}>
                  <span className="font-mono">{name}</span>: keep {side} branch
                </li>
              ))}
            </ul>
            <p>{recorded.justification}</p>
            <p className="text-xs text-muted-foreground">
              {recorded.actor_name} · {recorded.created_at}
            </p>
            <p className="break-all font-mono text-xs text-muted-foreground">
              {recorded.source_ref}@{recorded.source_hash.slice(0, 12)} →{' '}
              {recorded.target_ref}@{recorded.target_hash.slice(0, 12)}
            </p>
            <p className="text-xs text-muted-foreground">
              The branch still has to pass its checks and be approved before
              someone can merge it.
            </p>
          </article>
        ) : schema ? (
          <SchemaChoiceForm
            schema={schema}
            choices={choices}
            onChoice={(name, side) =>
              setChoices((value) => ({ ...value, [name]: side }))
            }
            note={note}
            onNote={setNote}
            pending={pending}
            complete={!!complete}
            onSubmit={(event) => void submit(event)}
          />
        ) : null}
        {context.error || error ? (
          <Said tone="bad">{context.error ?? error}</Said>
        ) : null}
        {decisions ? (
          <Fold title={<>Recorded decisions · {decisions.items.length}</>}>
            <div className="flex flex-col gap-2">
              {decisions.items.map((decision) => (
                <article
                  key={decision.id}
                  className="flex flex-col gap-0.5 border-t border-line-soft pt-1.5 text-[12.5px] [&>*]:m-0"
                >
                  <p className="break-all font-mono">{decision.table_key}</p>
                  <p className="text-muted-foreground">
                    {decision.actor_name} · {decision.created_at}
                  </p>
                  <p className="break-all font-mono text-muted-foreground">
                    {decision.source_ref}@{decision.source_hash.slice(0, 12)} →{' '}
                    {decision.target_ref}@{decision.target_hash.slice(0, 12)}
                  </p>
                  <ul>
                    {Object.entries(decision.columns).map(([name, side]) => (
                      <li key={name}>
                        {name}: {side}
                      </li>
                    ))}
                  </ul>
                  <p>{decision.justification}</p>
                </article>
              ))}
            </div>
          </Fold>
        ) : null}
        <BranchesLink
          search={{ env, branch: context.source || undefined }}
          className="self-start"
        >
          Check and merge the branch
        </BranchesLink>
      </div>
    </Block>
  )
}

function SchemaChoiceForm({
  schema,
  choices,
  onChoice,
  note,
  onNote,
  pending,
  complete,
  onSubmit,
}: {
  schema: BranchSchemaComparison
  choices: Record<string, Choice>
  onChoice: (name: string, side: Choice) => void
  note: string
  onNote: (value: string) => void
  pending: boolean
  complete: boolean
  onSubmit: (event: React.FormEvent) => void
}) {
  return (
    <form onSubmit={onSubmit}>
      <fieldset disabled={pending} className="flex flex-col gap-2.5">
        <legend className="sr-only">
          Schema choices for {schema.table_key}
        </legend>
        <Fold title="The commits you compare">
          <p className="break-all font-mono">
            {schema.source}@{schema.source_hash}
          </p>
          <p className="break-all font-mono">
            {schema.target}@{schema.target_hash}
          </p>
        </Fold>
        {schema.columns.length ? (
          schema.columns.map((column) => (
            <ColumnChoice
              key={column.name}
              column={column}
              choice={choices[column.name]}
              onChange={(side) => onChoice(column.name, side)}
            />
          ))
        ) : (
          <p className="m-0 text-[13px] text-muted-foreground">
            The columns of this table are the same on both.
          </p>
        )}
        <Labelled label="Note for the audit log">
          <Textarea
            required
            maxLength={4000}
            rows={3}
            value={note}
            onChange={(event) => onNote(event.target.value)}
          />
        </Labelled>
        <Button type="submit" disabled={!complete || !note.trim() || pending}>
          {pending ? 'Recording…' : 'Keep the decision'}
        </Button>
        <p className="m-0 text-xs leading-relaxed text-muted-foreground">
          This keeps your choices with the incident. The branch still has to
          pass its checks and be approved before someone can merge it.
        </p>
      </fieldset>
    </form>
  )
}

export function SchemaDecisions({
  env,
  incidentId,
  kind,
  assetId,
}: {
  env: string
  incidentId: string
  kind: string
  assetId?: string
}) {
  return /schema|merge/.test(kind.toLowerCase()) ? (
    <SchemaDecisionWorkspace
      key={`${env}:${incidentId}`}
      env={env}
      incidentId={incidentId}
      assetId={assetId}
    />
  ) : null
}
