/** Shows the project file of a model whose provider keeps no drafts, such as dbt. */
import * as React from 'react'
import { getTransformSource } from '@/lib/data/api/transform-editor'
import { PageHeader } from '@/components/phlo/page'
import { Mono } from '@/components/phlo/status'
import { ActionButton as Button } from '@/components/phlo/action-button'
import { Badge } from '@/components/ui/badge'
import type { TransformSource } from '@/lib/data/api/transform-editor'
import type { TransformModel } from '@/lib/data/api/transform'

type SourceState =
  | { state: 'loading' }
  | { state: 'ready'; source: TransformSource }
  | { state: 'unavailable'; message: string }

function useSource(env: string, model: string) {
  const [result, setResult] = React.useState<SourceState>({ state: 'loading' })
  React.useEffect(() => {
    let live = true
    setResult({ state: 'loading' })
    getTransformSource({ data: { env, model } }).then(
      (source) => {
        if (live) setResult({ state: 'ready', source })
      },
      (error) => {
        if (live)
          setResult({
            state: 'unavailable',
            message:
              error instanceof Error
                ? error.message
                : 'Could not read the model source.',
          })
      },
    )
    return () => {
      live = false
    }
  }, [env, model])
  return result
}

export function TransformSourceView({
  env,
  engine,
  model,
  onClose,
}: {
  env: string
  engine: string
  model: TransformModel
  onClose: () => void
}) {
  const result = useSource(env, model.model)
  const path =
    result.state === 'ready'
      ? (result.source.project_path ?? result.source.path)
      : (model.path ?? model.model)
  return (
    <section
      aria-label="Transform source"
      className="flex min-h-0 flex-1 flex-col overflow-hidden bg-card"
    >
      <PageHeader
        title={model.model}
        crumbs={[
          { label: 'Pipelines', to: '/pipelines' },
          { label: 'Transformations', to: '/transform' },
        ]}
        meta={`Project file · ${env}`}
        actions={
          <Button variant="outline" onClick={onClose}>
            Workspace
          </Button>
        }
      />
      <div className="flex flex-wrap items-center gap-3 border-b border-line px-5 py-3 text-xs text-muted-foreground">
        <Badge variant="neutral">Read only</Badge>
        <span>
          {engine} models are changed in the project. Edit <Mono>{path}</Mono>,
          then run <Mono>phlo materialize {model.asset_id}</Mono>.
        </span>
      </div>
      {result.state === 'loading' ? (
        <p role="status" className="p-5 text-sm text-muted-foreground">
          Reading {path}…
        </p>
      ) : result.state === 'unavailable' ? (
        <p role="alert" className="m-0 p-5 text-sm text-bad-text">
          {result.message}
        </p>
      ) : (
        <pre
          role="region"
          aria-label={`SQL source for ${model.model}`}
          tabIndex={0}
          className="m-0 min-h-80 flex-1 overflow-auto p-5 font-mono text-xs leading-6"
        >
          {result.source.sql}
        </pre>
      )}
    </section>
  )
}
