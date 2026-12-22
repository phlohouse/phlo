// @vitest-environment jsdom
/** Verifies that a model without drafts shows its project file and how to change it. */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { TransformSourceView } from './source-view'
import type * as React from 'react'
import type { TransformModel } from '@/lib/data/api/transform'

const api = vi.hoisted(() => ({ source: vi.fn() }))
vi.mock('@/lib/data/api/transform-editor', () => ({
  getTransformSource: api.source,
}))
vi.mock('@/components/phlo/page', () => ({
  PageHeader: ({ title }: { title: React.ReactNode }) => <h1>{title}</h1>,
}))
vi.mock('@/components/phlo/action-button', () => ({
  ActionButton: ({ children }: { children: React.ReactNode }) => (
    <button>{children}</button>
  ),
}))

const model: TransformModel = {
  asset_id: 'stg_events',
  key: ['stg_events'],
  model: 'fresh.stg_events',
  path: 'models/silver/stg_events.sql',
  editable: false,
  dependencies: [],
}

afterEach(() => {
  cleanup()
  api.source.mockReset()
})

describe('transform source view', () => {
  it('shows the file, says where to change it and offers no drafts', async () => {
    api.source.mockResolvedValue({
      env: 'dev',
      model: model.model,
      path: model.path,
      project_path: 'workflows/transforms/dbt/models/silver/stg_events.sql',
      sql: 'select 1 as id',
      editable: false,
      source_digest: 'a'.repeat(64),
      workspace_digest: null,
      model_version: null,
    })
    render(
      <TransformSourceView
        env="dev"
        engine="dbt"
        model={model}
        onClose={() => undefined}
      />,
    )

    expect(await screen.findByText('select 1 as id')).toBeTruthy()
    expect(
      screen.getByText('workflows/transforms/dbt/models/silver/stg_events.sql'),
    ).toBeTruthy()
    expect(screen.getByText('phlo materialize stg_events')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /draft/i })).toBeNull()
  })

  it('says why the file cannot be shown', async () => {
    api.source.mockRejectedValue(
      new Error('models/silver/stg_events.sql was not found.'),
    )
    render(
      <TransformSourceView
        env="dev"
        engine="dbt"
        model={model}
        onClose={() => undefined}
      />,
    )

    expect((await screen.findByRole('alert')).textContent).toBe(
      'models/silver/stg_events.sql was not found.',
    )
  })
})
