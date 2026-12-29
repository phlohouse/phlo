/** Every model by domain, for picking one. Those someone is changing come first. */
import * as React from 'react'
import { Link } from '@tanstack/react-router'
import { isOpen, modelDomains } from '@/lib/models'
import { remember, useRemembered } from '@/lib/remembered'
import { counted } from '@/lib/words'
import { Dot, LayerSwatch } from '@/components/phlo/status'
import { buttonVariants } from '@/components/ui/button'
import { SearchInput } from '@/components/ui/input'
import { Listed, ListedGroup } from '@/components/ui/listed'
import { Said } from '@/components/ui/notice'
import type { ChangeSummary } from '@/lib/data/api/changes'
import type { PickModel } from '@/lib/models'
import type { Env } from '@/lib/data/types'

const key = (env: string) => `phlo:picked-models:${env}`
const modelsOf = ({ models }: ChangeSummary) => models.map(({ model }) => model)
const names = (stored: unknown) =>
  Array.isArray(stored)
    ? stored.filter((item): item is string => typeof item === 'string')
    : []

function Line({
  env,
  model,
  on,
  changing,
}: {
  env: Env
  model: PickModel
  on: boolean
  /** Whether there is an open change to it, and whether it is only one's own. */
  changing?: 'you' | 'someone'
}) {
  return (
    <li>
      <Link
        to="/models"
        search={{ env, model: model.model }}
        aria-current={on}
        title={[model.model, model.description].filter(Boolean).join('. ')}
        className={buttonVariants({
          variant: 'item',
          className: 'flex min-h-7 gap-2 px-2 py-0',
        })}
      >
        {model.layer ? <LayerSwatch layer={model.layer} /> : null}
        <span className="min-w-0 flex-1 truncate font-mono text-[12.5px]">
          {model.name}
        </span>
        {changing ? (
          <>
            <span
              title={
                changing === 'you'
                  ? 'You are changing it'
                  : 'Someone is changing it'
              }
            >
              <Dot tone="info" />
            </span>
            <span className="sr-only">
              {changing === 'you'
                ? 'You are changing it'
                : 'Someone is changing it'}
            </span>
          </>
        ) : null}
      </Link>
    </li>
  )
}

export function ModelList({
  env,
  models,
  changes,
  picked,
}: {
  env: Env
  models: Array<PickModel>
  changes: Array<ChangeSummary>
  picked?: string
}) {
  const [typed, setTyped] = React.useState('')
  const [open, setOpen] = React.useState<ReadonlySet<string>>(new Set())
  const lately = useRemembered(key(env), names)
  React.useEffect(() => {
    if (picked && lately[0] !== picked)
      remember(
        key(env),
        [picked, ...lately.filter((name) => name !== picked)].slice(0, 5),
      )
  }, [env, picked, lately])
  const domains = React.useMemo(() => modelDomains(models), [models])
  // Few enough to see at a glance, so their domains start open.
  const few = models.length <= 20
  const unfinished = changes.filter(isOpen)
  const others = new Set(
    unfinished.filter(({ mine }) => !mine).flatMap(modelsOf),
  )
  const changing = new Set(unfinished.flatMap(modelsOf))
  const words = typed.trim().toLowerCase()
  const line = (model: PickModel) => (
    <Line
      key={model.model}
      env={env}
      model={model}
      on={model.model === picked}
      changing={
        others.has(model.model)
          ? 'someone'
          : changing.has(model.model)
            ? 'you'
            : undefined
      }
    />
  )
  const found = words
    ? models.filter((model) => model.model.toLowerCase().includes(words))
    : []
  const changed = models.filter((model) => changing.has(model.model))
  const near = lately.flatMap(
    (name) =>
      models.find((model) => model.model === name && !changing.has(name)) ?? [],
  )
  return (
    <div className="flex min-w-0 flex-col gap-4">
      <SearchInput
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
        placeholder={`Search ${counted(models.length, 'model')}`}
        aria-label="Search models"
      />
      {words ? (
        found.length ? (
          <Listed title={counted(found.length, 'model')}>
            {found.slice(0, 100).map(line)}
          </Listed>
        ) : (
          <Said className="px-2">No model is called that.</Said>
        )
      ) : (
        <>
          <Listed title={changed.length ? 'Being changed' : null}>
            {changed.map(line)}
          </Listed>
          <Listed
            title={near.length && models.length > 8 ? 'Used lately' : null}
          >
            {near.map(line)}
          </Listed>
          <Listed title="All models">
            {domains.length === 1
              ? domains.flatMap(({ items }) => items.map(line))
              : domains.map(({ domain, items }) => (
                  <ListedGroup
                    key={domain}
                    title={domain}
                    count={items.length}
                    open={open.has(domain) !== few}
                    onToggle={() =>
                      setOpen((before) => {
                        const after = new Set(before)
                        if (!after.delete(domain)) after.add(domain)
                        return after
                      })
                    }
                  >
                    {items.map(line)}
                  </ListedGroup>
                ))}
          </Listed>
        </>
      )}
    </div>
  )
}
