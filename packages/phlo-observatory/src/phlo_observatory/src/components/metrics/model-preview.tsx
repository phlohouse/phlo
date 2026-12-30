/** Runs generated read-only metric SQL through the existing Query permission boundary. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { getMetricPreviewSql } from '@/lib/data/api/metrics'
import { getQuerySession, submitQuery } from '@/lib/data/api/query'
import { ResultsGrid } from '@/components/query/result-views'
import { ActionButton } from '@/components/phlo/action-button'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Block } from '@/components/ui/split'
import { counted } from '@/lib/words'
import { Said } from '@/components/ui/notice'
import { CheckLine } from '@/components/ui/checkbox'
import { Fold } from '@/components/ui/fold'
import { IfPage } from '@/components/phlo/if-page'
import type { QuerySession } from '@/lib/data/api/query'
import type { MetricModel } from '@/lib/data/api/metrics'

export function MetricModelPreview({
  model,
  env,
}: {
  model: MetricModel
  env: string
}) {
  const [groups, setGroups] = React.useState<Array<string>>([])
  const [sql, setSql] = React.useState('')
  const [session, setSession] = React.useState<QuerySession>()
  const [error, setError] = React.useState<string>()
  const [busy, setBusy] = React.useState(false)
  const queryPermission = useActionPermission('v1_query_submit')
  const active = React.useRef(true)
  React.useEffect(() => {
    active.current = true
    return () => {
      active.current = false
    }
  }, [])
  const preview = async () => {
    setBusy(true)
    setError(undefined)
    setSession(undefined)
    setSql('')
    try {
      const generated = await getMetricPreviewSql({
        data: { env, id: model.model_id, group_by: groups },
      })
      if (!active.current) return
      if (generated.version !== model.version)
        throw new Error('The draft changed. Load the page again first.')
      setSql(generated.sql)
      let next = await submitQuery({ data: { env, sql: generated.sql } })
      while (
        active.current &&
        !['completed', 'failed', 'cancelled'].includes(next.status)
      ) {
        setSession(next)
        await new Promise((resolve) => window.setTimeout(resolve, 750))
        if (!active.current) return
        next = await getQuerySession({ data: { env, id: next.id } })
      }
      if (!active.current) return
      setSession(next)
      if (next.error) setError(next.error)
    } catch (caught) {
      if (active.current)
        setError(
          caught instanceof Error ? caught.message : 'That did not work.',
        )
    } finally {
      if (active.current) setBusy(false)
    }
  }
  return (
    <Block title="Try it">
      <div className="flex flex-col gap-2">
        {model.dimensions.length ? (
          <fieldset className="m-0 flex flex-wrap gap-x-5 gap-y-1 border-0 p-0">
            <legend className="mb-1 p-0 text-[12.5px] text-muted-foreground">
              Split it by
            </legend>
            {model.dimensions.map((dimension) => (
              <CheckLine
                key={dimension.name}
                checked={groups.includes(dimension.name)}
                onCheckedChange={(on) =>
                  setGroups((items) =>
                    on
                      ? [...items, dimension.name]
                      : items.filter((item) => item !== dimension.name),
                  )
                }
              >
                {dimension.name}
              </CheckLine>
            ))}
          </fieldset>
        ) : null}
        <ActionButton
          operation="v1_metric_model_preview"
          className="self-start"
          onClick={() => void preview()}
          disabled={
            busy ||
            model.source_status === 'unavailable' ||
            !queryPermission.allowed
          }
        >
          {busy ? 'Running…' : 'Run'}
        </ActionButton>
        {model.source_status === 'unavailable' ? (
          <Said tone="warn">
            {model.source_reason ??
              'phlo can’t read its table. Edit the draft and choose another one.'}
          </Said>
        ) : null}
        {!queryPermission.allowed ? (
          <p className="m-0 text-[12.5px] text-muted-foreground">
            {queryPermission.reason}
          </p>
        ) : null}
        {error ? <Said tone="bad">{error}</Said> : null}
        {session?.status === 'completed' && session.result ? (
          <div className="flex max-h-[320px] min-h-[150px] flex-col overflow-hidden rounded-lg border border-line">
            <Said tone="ok" className="border-b border-line px-2.5 py-1">
              {counted(session.result.rows.length, 'row')}
              {session.result.has_more ? ', and there are more' : ''}
            </Said>
            <ResultsGrid result={session.result} />
          </div>
        ) : null}
        {sql ? (
          <>
            <Fold title="Show SQL">
              <pre className="max-h-72 overflow-auto rounded-md bg-sunken p-2 font-mono text-xs whitespace-pre-wrap">
                {sql}
              </pre>
            </Fold>
            <IfPage name="query">
              <ActionButton
                variant="outline"
                className="self-start"
                render={<Link to="/query" search={{ env, sql }} />}
              >
                Open in Query
              </ActionButton>
            </IfPage>
          </>
        ) : null}
      </div>
    </Block>
  )
}
