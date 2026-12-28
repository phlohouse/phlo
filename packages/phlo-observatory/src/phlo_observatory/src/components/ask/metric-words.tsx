/** What each metric, and each part it is counted from, is: by hand or from drafts. */
import {
  draftedMetricWordsSchema,
  saveMetricDescriptions,
} from '@/lib/data/api/assistant'
import { useDraftedWords } from '@/lib/use-drafted-words'
import { counted } from '@/lib/words'
import {
  DraftBar,
  SaveWords,
  Words,
  useSaveWords,
} from '@/components/ask/wording'
import { useAssistant } from '@/components/ask/assistant'
import { useActionPermission } from '@/components/phlo/action-availability'
import { Button } from '@/components/ui/button'
import { ListPad, PickHeader } from '@/components/ui/split'
import { DataTable } from '@/components/ui/table'
import type { Ask, semanticPartSchema } from '@/lib/data/api/assistant'
import type { SemanticCatalog } from '@/lib/data/api/semantic'
import type { Env } from '@/lib/data/types'
import type { z } from 'zod'

type Part = z.infer<typeof semanticPartSchema>
type Described = {
  part: Part
  model: string | null
  name: string
  description: string | null
}

const kinds: Record<Part, string> = {
  metric: 'Metric',
  model: 'The table',
  entity: 'What rows are about',
  dimension: 'Way to split',
  measure: 'Measure',
}
const keyOf = ({ part, model, name }: Omit<Described, 'description'>) =>
  JSON.stringify([part, model, name])
const ofKey = (key: string) => {
  const [part, model, name] = JSON.parse(key) as [Part, string | null, string]
  return { part, name, ...(model ? { model } : {}) }
}

function draftsIn(result: Ask['result']) {
  const drafts = draftedMetricWordsSchema.safeParse(result)
  return Object.fromEntries(
    drafts.success
      ? drafts.data.items.map(({ text, unsure, ...one }) => [
          keyOf(one),
          { text, unsure },
        ])
      : [],
  )
}

/** Every part of the project's metrics that can have a description. */
export function partsOf(catalog: SemanticCatalog) {
  const metrics = catalog.metrics.map(({ name, description }): Described => ({
    part: 'metric',
    model: null,
    name,
    description,
  }))
  const models = catalog.models.map(
    ({ name, table, description, measures }) => ({
      key: name,
      title: table,
      rows: [
        { part: 'model', model: null, name, description },
        ...catalog.dimensions
          .filter(({ model }) => model === name)
          .map((one) => ({
            part:
              one.type === 'entity'
                ? ('entity' as const)
                : ('dimension' as const),
            model: name,
            name: one.name,
            description: one.description,
          })),
        ...measures.map((one) => ({
          part: 'measure' as const,
          model: name,
          name: one.name,
          description: one.description,
        })),
      ] as Array<Described>,
    }),
  )
  return [{ key: 'metrics', title: 'Metrics', rows: metrics }, ...models]
}

export function MetricWords({
  env,
  catalog,
  onClose,
}: {
  env: Env
  catalog: SemanticCatalog
  onClose: () => void
}) {
  const canWrite = useActionPermission('v1_semantic_descriptions_save').allowed
  const { ready } = useAssistant()
  const groups = partsOf(catalog)
  const all = groups.flatMap(({ rows }) => rows)
  const missing = all.filter(({ description }) => !description)
  const drafting = useDraftedWords({
    env,
    kind: 'semantic_descriptions',
    ready: ready && canWrite,
    read: draftsIn,
    open: (key) => missing.some((one) => keyOf(one) === key),
  })
  const { wording } = drafting
  const saving = useSaveWords(drafting, (words) =>
    saveMetricDescriptions({
      data: {
        env,
        items: Object.entries(words).map(([key, description]) => ({
          ...ofKey(key),
          description,
        })),
      },
    }),
  )
  return (
    <section
      aria-label="Descriptions"
      className="@container flex min-w-0 flex-1 flex-col @two/page:min-h-0 @two/page:overflow-auto"
    >
      <PickHeader
        title="Descriptions"
        actions={
          <Button variant="outline" onClick={onClose}>
            Close
          </Button>
        }
      >
        They show wherever people pick a metric: here, on the Query page, in
        notebooks and in BI tools.
      </PickHeader>
      {canWrite ? (
        <ListPad className="flex flex-col gap-2 py-2 empty:hidden">
          <DraftBar
            missing={
              missing.length
                ? `${missing.length} of ${counted(all.length, 'part')} ${missing.length === 1 ? 'has' : 'have'} no description`
                : null
            }
            drafting={drafting}
            saving={saving}
            onDraft={() => drafting.ask({ kind: 'semantic_descriptions' })}
          />
        </ListPad>
      ) : null}
      <DataTable
        label="Descriptions"
        frameless
        stacks
        rowKey={keyOf}
        groups={groups}
        columns={[
          {
            key: 'name',
            head: 'Name',
            kind: 'code',
            heads: true,
            wrap: true,
            className: '@max-two/page:flex-1',
            cell: ({ name }) => name,
          },
          {
            key: 'kind',
            head: 'Kind',
            className: 'text-muted-foreground',
            cell: ({ part }) => kinds[part],
          },
          {
            key: 'about',
            head: 'What it is',
            phone: 'line',
            wrap: true,
            cell: (one) => (
              <Words
                id={keyOf(one)}
                name={one.name}
                now={one.description}
                wording={wording}
                saving={saving}
                canWrite={canWrite}
              />
            ),
          },
        ]}
      />
      <SaveWords wording={wording} saving={saving} />
    </section>
  )
}
